import os
import json
from collections import deque
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD
from gui_support import elapsed, terminate_tree
from progress_list import ProgressList
from log_pipeline import consume_output, LatestProgress
from tray import SystemTray

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / 'worker.py'
MEDIA_EXTENSIONS = {'.mp4', '.mkv', '.mov', '.avi', '.webm', '.m4v', '.mp3', '.wav',
                    '.m4a', '.flac', '.aac', '.ogg', '.opus', '.wma', '.mpeg', '.mpg', '.ts', '.m2ts'}
os.chdir(ROOT)


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title('视频文稿提取')
        self.geometry('900x700')
        self.minsize(720, 580)
        self.destination = tk.StringVar(value=str(ROOT / '输出文稿'))
        self.output_mode = tk.StringVar(value='source')
        self.auto_organize = tk.BooleanVar(value=False)
        self.device = tk.StringVar(value='自动（优先显卡）')
        self.status = tk.StringVar(value='请添加视频或音频文件')
        self.messages = queue.Queue()
        self.latest_progress = LatestProgress()
        self.log_messages = queue.Queue(maxsize=500)
        self.critical_logs = queue.Queue(maxsize=500)
        self.log_dropped = 0
        self.log_lock = threading.Lock()
        self.process = None
        self.running = False
        self.pause_requested = False
        self.cancel_requested = False
        self.cancel_event = None
        self.current_key = None
        self.close_after_cancel = False
        self.tray_ready = False
        self.tray_hidden = False
        self.exiting = False
        self.tray = SystemTray(lambda kind, value=None: self.messages.put((kind, None, value)))
        self.scans_pending = 0
        self.jobs = {}
        self.known_paths = set()
        self.next_id = 0
        frame = ttk.Frame(self, padding=18)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='视频文稿提取', font=('Microsoft YaHei UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='拖入文件或文件夹，或使用按钮添加；按顺序逐个提取').pack(anchor='w', pady=(2, 10))
        controls = ttk.Frame(frame)
        controls.pack(fill='x', pady=(0, 5))
        self.add_button = ttk.Button(controls, text='添加文件…', command=self.pick_files)
        self.add_button.pack(side='left')
        self.folder_button = ttk.Button(controls, text='添加文件夹…', command=self.pick_folder)
        self.folder_button.pack(side='left', padx=(8, 0))
        self.remove_button = ttk.Button(controls, text='移除选中', command=self.remove_selected)
        self.remove_button.pack(side='left', padx=(8, 0))
        self.clear_button = ttk.Button(controls, text='清空列表', command=self.clear_jobs)
        self.clear_button.pack(side='left', padx=(8, 0))
        self.retry_button = ttk.Button(controls, text='重试失败/取消项', command=self.retry_failed)
        self.retry_button.pack(side='left', padx=(8, 0))
        ttk.Label(controls, text='可按住 Ctrl 或 Shift 多选').pack(side='right')
        table_frame = ttk.Frame(frame)
        table_frame.pack(fill='both', expand=True)
        self.table = ProgressList(table_frame)
        self.table.pack(fill='both', expand=True)
        for widget in (self.table, table_frame):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind('<<Drop>>', self.on_drop)
        locations = ttk.Frame(frame)
        locations.pack(fill='x', pady=(10, 3))
        ttk.Label(locations, text='TXT 输出位置：').pack(side='left')
        self.source_radio = ttk.Radiobutton(locations, text='原文件所在文件夹', variable=self.output_mode,
                                            value='source', command=self.update_output_controls)
        self.source_radio.pack(side='left', padx=(0, 12))
        self.custom_radio = ttk.Radiobutton(locations, text='指定文件夹', variable=self.output_mode,
                                            value='custom', command=self.update_output_controls)
        self.custom_radio.pack(side='left')
        outrow = ttk.Frame(frame)
        outrow.pack(fill='x')
        self.destination_entry = ttk.Entry(outrow, textvariable=self.destination)
        self.destination_entry.pack(side='left', fill='x', expand=True)
        self.browse_button = ttk.Button(outrow, text='浏览…', command=self.pick_dir)
        self.browse_button.pack(side='left', padx=(8, 0))
        self.organize_check = ttk.Checkbutton(frame, text='转写完成后自动整理文稿（本地合并连续发言）', variable=self.auto_organize, command=self.update_waiting_stages)
        self.organize_check.pack(anchor='w', pady=(7, 0))
        options = ttk.Frame(frame)
        options.pack(fill='x', pady=(9, 10))
        ttk.Label(options, text='运行方式').pack(side='left')
        self.device_box = ttk.Combobox(options, textvariable=self.device, state='readonly', width=20,
                                       values=('自动（优先显卡）', 'CPU'))
        self.device_box.pack(side='left', padx=10)
        self.start_button = ttk.Button(options, text='开始队列', command=self.start)
        self.start_button.pack(side='right')
        self.pause_button = ttk.Button(options, text='处理完当前项后暂停', command=self.pause, state='disabled')
        self.pause_button.pack(side='right', padx=8)
        self.cancel_button = ttk.Button(options, text='取消当前项', command=self.cancel_current, state='disabled')
        self.cancel_button.pack(side='right')
        ttk.Button(options, text='整理已有文稿', command=self.open_organizer).pack(side='right')
        ttk.Label(frame, textvariable=self.status).pack(anchor='w', pady=(6, 6))
        self.elapsed_text = tk.StringVar(value='— 表示当前步骤无法准确计算百分比')
        ttk.Label(frame, textvariable=self.elapsed_text).pack(anchor='w')
        self.log = tk.Text(frame, height=9, wrap='word', state='disabled', font=('Microsoft YaHei UI', 9))
        self.log.pack(fill='both', expand=True)
        ttk.Label(frame, text='TXT 保存到所选位置；SRT、JSON 留档在本工具的“归档文件”中。').pack(anchor='w', pady=(7, 0))
        self.update_output_controls()
        self.after(150, self.poll)
        self.after(500, self.update_elapsed)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.tray.start()

    def pick_files(self):
        paths = filedialog.askopenfilenames(title='选择视频或音频（可多选）', filetypes=[
            ('视频和音频', '*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.mp3 *.wav *.m4a *.flac *.aac *.ogg *.opus'),
            ('所有文件', '*.*')])
        self.add_paths(paths)

    def pick_folder(self):
        path = filedialog.askdirectory(title='选择音视频文件夹（包含子文件夹）')
        if path:
            self.add_paths([path])

    def on_drop(self, event):
        try:
            paths = self.tk.splitlist(event.data)
        except tk.TclError as exc:
            self.append(f'无法读取拖入的路径：{exc}')
            return
        self.add_paths(paths)

    def add_paths(self, paths):
        """Scan dropped/selected folders off the UI thread, preserving drop order."""
        paths = [os.path.abspath(str(path)) for path in paths]
        if not paths:
            return
        self.scans_pending += 1
        self.append('正在查找拖入或选中文件夹中的音视频……')
        threading.Thread(target=self.scan_paths, args=(paths,), daemon=True).start()

    def scan_paths(self, paths):
        found, errors = [], []
        total = 0
        extra_errors = 0
        def add_found(path):
            nonlocal total
            found.append(str(path))
            total += 1
            if len(found) >= 40:
                self.messages.put(('scan_batch', list(found), None))
                found.clear()
        def onerror(error):
            nonlocal extra_errors
            if len(errors) < 30:
                errors.append(str(error))
            else:
                extra_errors += 1
        try:
            for raw in paths:
                path = Path(raw)
                if path.is_file():
                    if path.suffix.lower() in MEDIA_EXTENSIONS:
                        add_found(path)
                    else:
                        onerror(f'不是支持的音视频文件：{path}')
                elif path.is_dir():
                    for current, dirs, files in os.walk(path, topdown=True, onerror=onerror, followlinks=False):
                        dirs[:] = sorted((d for d in dirs if not (Path(current) / d).is_symlink()), key=str.casefold)
                        for name in sorted(files, key=str.casefold):
                            candidate = Path(current) / name
                            if candidate.suffix.lower() in MEDIA_EXTENSIONS and candidate.is_file():
                                add_found(candidate)
                else:
                    onerror(f'找不到文件或文件夹：{path}')
        except Exception as exc:
            onerror(f'扫描中断：{exc}')
        if found:
            self.messages.put(('scan_batch', found, None))
        if extra_errors:
            errors.append(f'另有 {extra_errors} 条扫描错误未逐条显示。')
        self.messages.put(('scan_done', total, errors))

    def add_files(self, paths):
        added = 0
        for path in paths:
            path = os.path.abspath(str(path))
            normalized = os.path.normcase(path)
            if normalized in self.known_paths:
                continue
            self.next_id += 1
            key = str(self.next_id)
            self.jobs[key] = {'path': path, 'status': '等待中'}
            self.table.insert('', 'end', iid=key, values=('等待中', path))
            self.table.update_row(key, total=2 if (self.organize_after if self.running else self.auto_organize.get()) else 1)
            self.known_paths.add(normalized)
            added += 1
        if added:
            if self.running:
                self.run_total += added
                self.append(f'已追加 {added} 个文件到队尾，本次队列共 {self.run_total} 项。')
            else:
                self.status.set(f'已添加 {added} 个文件，列表共 {len(self.jobs)} 项')
        return added

    def remove_selected(self):
        for key in self.table.selection():
            self.table.delete(key)
            job = self.jobs.pop(key, None)
            if job:
                self.known_paths.discard(os.path.normcase(os.path.abspath(job['path'])))
        self.status.set(f'列表共 {len(self.jobs)} 项')

    def clear_jobs(self):
        self.table.delete(*self.table.get_children())
        self.jobs.clear()
        self.known_paths.clear()
        self.status.set('请添加视频或音频文件')

    def retry_failed(self):
        count = 0
        for key in self.table.get_children():
            if self.jobs[key]['status'] in ('失败', '已取消'):
                self.set_job_status(key, '等待中')
                self.table.update_row(key, percent=0, done=0, phase='waiting', total=2 if self.auto_organize.get() else 1)
                count += 1
        self.status.set(f'已将 {count} 个失败或取消项设为等待中；点击“开始队列”重试')

    def update_waiting_stages(self):
        for key, job in self.jobs.items():
            if job['status'] == '等待中':
                self.table.update_row(key, total=2 if self.auto_organize.get() else 1)

    def set_job_status(self, key, status):
        self.jobs[key]['status'] = status
        self.table.set(key, 'status', status)

    def open_organizer(self):
        pythonw = Path(sys.executable).with_name('pythonw.exe')
        subprocess.Popen([str(pythonw), str(ROOT / 'organizer_gui.py')], cwd=ROOT)

    def pick_dir(self):
        path = filedialog.askdirectory(title='选择输出文件夹')
        if path:
            self.destination.set(path)

    def append(self, line):
        self.append_batch([line])

    def append_batch(self, lines):
        if not lines:
            return
        self.log.configure(state='normal')
        self.log.insert('end', '\n'.join(lines) + '\n')
        count = int(self.log.index('end-1c').split('.')[0])
        if count > 2000:
            self.log.delete('1.0', f'{count - 2000}.0')
        chars = self.log.count('1.0', 'end-1c', 'chars')
        if chars and chars[0] > 250000:
            self.log.delete('1.0', 'end-250001c')
        self.log.see('end')
        self.log.configure(state='disabled')

    def set_controls(self, active):
        state = 'disabled' if active else 'normal'
        for widget in (self.remove_button, self.clear_button, self.retry_button,
                       self.source_radio, self.custom_radio, self.organize_check, self.start_button):
            widget.configure(state=state)
        self.device_box.configure(state='disabled' if active else 'readonly')
        self.pause_button.configure(state='normal' if active else 'disabled')
        self.cancel_button.configure(state='normal' if active else 'disabled')
        self.update_output_controls()

    def update_output_controls(self):
        enabled = not self.running and self.output_mode.get() == 'custom'
        for widget in (self.destination_entry, self.browse_button):
            widget.configure(state='normal' if enabled else 'disabled')

    def start(self):
        if self.running:
            return
        pending = [key for key in self.table.get_children() if self.jobs[key]['status'] == '等待中']
        if not pending or (self.output_mode.get() == 'custom' and not self.destination.get().strip()):
            messagebox.showerror('无法开始', '请添加等待处理的文件；选择指定文件夹时请填写路径。失败或取消项可先点击“重试失败/取消项”。')
            return
        self.output_path = os.path.abspath(self.destination.get().strip()) if self.output_mode.get() == 'custom' else None
        self.organize_after = self.auto_organize.get()
        self.update_waiting_stages()
        self.run_mode = 'cpu' if self.device.get() == 'CPU' else 'auto'
        self.run_total = len(pending)
        self.run_done = 0
        self.run_failed = 0
        self.run_cancelled = 0
        self.run_started = time.monotonic()
        self.running = True
        self.pause_requested = False
        self.set_controls(True)
        location = self.output_path if self.output_path else '各原文件所在文件夹'
        self.append(f'开始队列：{self.run_total} 个文件，TXT 输出至 {location}；自动整理：{"是" if self.organize_after else "否"}')
        self.start_next()

    def pause(self):
        self.pause_requested = True
        self.pause_button.configure(state='disabled')
        self.status.set('将在当前文件处理结束后暂停')
        self.append('已请求暂停：当前文件完成后停止，未处理项保留在队列中。')

    def cancel_current(self):
        if not self.running or self.current_key is None or self.cancel_requested:
            return
        if self.process is not None and self.process.poll() is not None:
            self.append('当前文件已结束，正在更新状态。')
            return
        self.cancel_requested = True
        self.pause_requested = True
        self.cancel_event.set()
        self.cancel_button.configure(state='disabled')
        self.pause_button.configure(state='disabled')
        self.status.set('正在取消当前任务，后续文件将保留在队列中……')
        self.append('正在取消当前任务；已完成的文件会保留。')
        if self.process is not None:
            threading.Thread(target=self.stop_process, args=(self.process,), daemon=True).start()

    def stop_process(self, process):
        try:
            terminate_tree(process)
        except Exception as exc:
            self.messages.put(('notice', None, f'取消任务失败：{exc}'))

    def refresh_overall(self):
        total = elapsed(time.monotonic() - self.run_started)
        current = elapsed(time.monotonic() - self.item_started) if self.running and self.current_key else '--:--:--'
        self.elapsed_text.set(f'总体：已结束 {self.run_done}/{self.run_total} 项（成功 {self.run_done - self.run_failed - self.run_cancelled}，失败 {self.run_failed}，取消 {self.run_cancelled}）；队列用时 {total}；当前文件 {current}')

    def update_elapsed(self):
        if self.running:
            self.refresh_overall()
        self.after(500, self.update_elapsed)

    def start_next(self):
        if self.pause_requested:
            self.finish_queue(paused=True)
            return
        pending = [key for key in self.table.get_children() if self.jobs[key]['status'] == '等待中']
        if not pending:
            if self.scans_pending:
                self.status.set('正在扫描文件夹，完成后继续队列……')
                return
            self.finish_queue(paused=False)
            return
        key = pending[0]
        source = self.jobs[key]['path']
        self.current_key = key
        self.item_started = time.monotonic()
        self.cancel_requested = False
        self.cancel_event = threading.Event()
        self.set_job_status(key, '准备中')
        self.table.update_row(key, phase='transcribe', percent=None, done=0, total=2 if self.organize_after else 1)
        self.table.see(key)
        self.status.set(f'正在处理 {self.run_done + 1}/{self.run_total}：{Path(source).name}')
        self.append(f'\n[{self.run_done + 1}/{self.run_total}] {source}')
        target = self.output_path or str(Path(source).parent)
        args = [sys.executable, '-u', str(WORKER), source, target, self.run_mode,
                '--archive-dir', str(ROOT / '归档文件')]
        if self.organize_after:
            args.append('--organize')
        threading.Thread(target=self.run_worker, args=(key, args, self.cancel_event), daemon=True).start()

    def run_worker(self, key, args, cancel_event):
        task_temp = None
        try:
            env = os.environ.copy()
            (ROOT / 'temp').mkdir(exist_ok=True)
            task_temp = tempfile.mkdtemp(prefix='queue_', dir=ROOT / 'temp')
            env.update(PYTHONUTF8='1', MODELSCOPE_CACHE=str(ROOT / 'models'),
                       HF_HOME=str(ROOT / 'models' / 'huggingface'),
                       TORCH_HOME=str(ROOT / 'models' / 'torch'),
                       TEMP=task_temp, TMP=task_temp, TRANSCRIPT_JOB_TEMP=task_temp)
            process = subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.messages.put(('started', key, process))
            if cancel_event.is_set():
                self.stop_process(process)
            self.read_worker(key, process, task_temp)
            task_temp = None
        except Exception as exc:
            self.messages.put(('notice', key, f'无法启动：{exc}'))
            self.messages.put(('done', key, -1))
        finally:
            if task_temp:
                self.cleanup_temp(task_temp)

    def cleanup_temp(self, path):
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            self.messages.put(('notice', None, f'临时文件清理失败：{path}；{exc}'))

    def queue_log(self, level, line):
        # The full, untruncated stream remains on disk. Bound GUI memory and work.
        if len(line) > 4000:
            line = line[:4000] + ' …（本行过长，完整内容见日志文件）'
        display = f'[{level}] {line}'
        try:
            (self.critical_logs if level in ('WARNING', 'ERROR') else self.log_messages).put_nowait(display)
        except queue.Full:
            with self.log_lock:
                self.log_dropped += 1

    def read_worker(self, key, process, task_temp):
        log_path = ROOT / '运行日志' / (Path(task_temp).name + '.log')
        self.messages.put(('notice', key, f'完整日志：{log_path}'))
        try:
            code, _ = consume_output(process, lambda value: self.latest_progress.put(key, value),
                                     self.queue_log, log_path)
        except Exception as exc:
            self.messages.put(('notice', key, f'读取子进程日志失败：{exc}'))
            code = -1
        self.cleanup_temp(task_temp)
        self.messages.put(('done', key, code))

    def apply_progress(self, key, value):
        if value and key in self.jobs:
            self.table.update_row(key, **value)
            self.jobs[key]['status'] = value.get('status', self.jobs[key]['status'])

    def finish_queue(self, paused):
        self.running = False
        self.process = None
        self.set_controls(False)
        self.refresh_overall()
        pending = sum(job['status'] == '等待中' for job in self.jobs.values())
        label = '已暂停' if paused else '队列处理完成'
        self.status.set(f'{label}：已处理 {self.run_done} 项，失败 {self.run_failed} 项，取消 {self.run_cancelled} 项，等待 {pending} 项')
        self.append(self.status.get())
        if not paused:
            if self.tray_hidden:
                self.tray.notify(f'队列已完成：处理 {self.run_done} 项，失败 {self.run_failed} 项。点击托盘图标查看。')
            else:
                messagebox.showinfo('队列处理完成', f'本次处理 {self.run_done} 项，其中失败 {self.run_failed} 项。\n失败项可在查看日志后重试。')

    def poll(self):
        for progress_key, progress_value in self.latest_progress.pop_all().items():
            self.apply_progress(progress_key, progress_value)
        deadline = time.monotonic() + .008
        try:
            for _ in range(30):
                if time.monotonic() >= deadline:
                    break
                kind, key, value = self.messages.get_nowait()
                if kind in ('line', 'notice'):
                    if value:
                        self.append(value)
                elif kind == 'tray_ready':
                    self.tray_ready = True
                elif kind == 'tray_show':
                    self.show_window()
                elif kind == 'tray_exit':
                    self.exit_application()
                elif kind == 'tray_error':
                    self.tray_ready = False
                    if not self.exiting:
                        self.append(f'托盘图标不可用：{value}。关闭窗口时不会转入后台。')
                        if self.tray_hidden:
                            self.show_window()
                            messagebox.showwarning('托盘图标不可用', '托盘图标已停止，窗口已恢复；请保持窗口打开以继续处理。')
                elif kind == 'tray_stopped':
                    self.destroy()
                    return
                elif kind == 'started':
                    self.process = value
                    if self.cancel_requested and value.poll() is None:
                        threading.Thread(target=self.stop_process, args=(value,), daemon=True).start()
                elif kind == 'scan_batch':
                    self.add_files(key)
                elif kind == 'scan_done':
                    self.scans_pending -= 1
                    self.append(f'扫描完成：找到 {key} 个音视频；重复路径已跳过。')
                    for error in value:
                        self.append('跳过：' + error)
                    if self.running and self.current_key is None:
                        self.start_next()
                elif kind == 'done' and self.running and key in self.jobs:
                    self.apply_progress(key, self.latest_progress.pop(key))
                    self.process = None
                    cancelled = self.cancel_requested
                    self.set_job_status(key, '已取消' if cancelled else ('完成' if value == 0 else '失败'))
                    self.table.update_row(key, phase='cancelled' if cancelled else ('complete' if value == 0 else 'failed'))
                    self.run_done += 1
                    self.run_failed += value != 0 and not cancelled
                    self.run_cancelled += cancelled
                    self.current_key = None
                    self.append('当前任务已取消。' if cancelled else ('处理完成。' if value == 0 else f'处理失败（退出代码 {value}），继续处理下一项。'))
                    if self.close_after_cancel:
                        self.finish_exit()
                        continue
                    self.start_next()
        except queue.Empty:
            pass
        lines = []
        for source in (self.critical_logs, self.log_messages):
            for _ in range(50):
                try:
                    lines.append(source.get_nowait())
                except queue.Empty:
                    break
        with self.log_lock:
            dropped, self.log_dropped = self.log_dropped, 0
        if dropped:
            lines.append(f'（日志输出过快，省略 {dropped} 条界面日志，完整内容见日志文件）')
        self.append_batch(lines)
        self.after(150, self.poll)

    def show_window(self):
        if self.exiting:
            return
        self.tray_hidden = False
        self.deiconify()
        self.state('normal')
        self.lift()
        self.focus_force()

    def close(self):
        if self.exiting:
            return
        if self.running or self.scans_pending:
            if self.tray_ready:
                self.tray_hidden = True
                self.withdraw()
                self.tray.notify('任务仍在后台运行。点击托盘图标可重新打开窗口。')
                return
            messagebox.showwarning('托盘暂不可用', '无法安全转入后台，请保持窗口打开，或等待托盘图标出现后重试。')
            return
        self.exit_application()

    def exit_application(self):
        if self.exiting:
            return
        if self.running:
            if self.tray_hidden:
                self.show_window()
            if not messagebox.askyesno('任务正在运行', '退出程序会中止当前任务，并放弃未处理的队列。确定退出吗？'):
                return
            if self.current_key is not None:
                self.close_after_cancel = True
                self.cancel_current()
                return
        self.finish_exit()

    def finish_exit(self):
        if self.exiting:
            return
        self.exiting = True
        def stop_tray():
            try:
                self.tray.stop()
            finally:
                self.messages.put(('tray_stopped', None, None))
        threading.Thread(target=stop_tray, daemon=True).start()
        # If the OS tray does not respond, do not leave an invisible process behind.
        self.after(5000, self.destroy)


if __name__ == '__main__':
    App().mainloop()
