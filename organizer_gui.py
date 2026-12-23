import os
import json
from collections import deque
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from gui_support import terminate_tree
from progress_list import ProgressList
from log_pipeline import consume_output, LatestProgress
from tray import SystemTray
from datetime import datetime
import uuid

ROOT = Path(__file__).resolve().parent


class Organizer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('访谈文稿整理')
        self.geometry('790x570')
        self.minsize(690, 500)
        self.src = tk.StringVar()
        self.dst = tk.StringVar(value=str(ROOT / '整理结果'))
        self.semantic = tk.BooleanVar(value=False)
        self.url = tk.StringVar(value='http://127.0.0.1:11434/v1')
        self.model = tk.StringVar()
        self.key = tk.StringVar()
        self.status = tk.StringVar(value='请选择已有文稿')
        self.events = queue.Queue()
        self.latest_progress = LatestProgress()
        self.log_events = queue.Queue(maxsize=500)
        self.critical_logs = queue.Queue(maxsize=500)
        self.log_lock = threading.Lock()
        self.log_dropped = 0
        self.process = None
        self.running = False
        self.cancel_event = None
        self.close_after_cancel = False
        self.tray_ready = False
        self.tray_hidden = False
        self.exiting = False
        self.tray = SystemTray(lambda kind, value=None: self.events.put((kind, value)), title='访谈文稿整理', name='transcript-organizer')
        frame = ttk.Frame(self, padding=18)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='访谈文稿整理', font=('Microsoft YaHei UI', 17, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='保留原文 · 合并连续发言 · 可选模型校对').pack(anchor='w', pady=(3, 10))
        self.path_row(frame, '选择已有 TXT 或 FunASR JSON 文稿', self.src, self.pick_file)
        self.path_row(frame, '选择输出文件夹', self.dst, self.pick_folder)
        ttk.Checkbutton(frame, text='高级选项：启用模型语义校对（默认关闭）', variable=self.semantic,
                        command=self.toggle_model).pack(anchor='w', pady=(2, 6))
        box = ttk.LabelFrame(frame, text='模型服务配置', padding=10)
        self.model_box = box
        for row, label, var, hidden in [(1, 'API 地址', self.url, False), (2, '模型名称', self.model, False), (3, 'API Key（本地模型可留空）', self.key, True)]:
            ttk.Label(box, text=label).grid(row=row, column=0, sticky='w', pady=3)
            ttk.Entry(box, textvariable=var, show='*' if hidden else '').grid(row=row, column=1, sticky='ew', padx=(8, 0), pady=3)
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text='启用后文稿会发送到所填服务；使用在线服务可能产生费用。密钥不会保存。', wraplength=700).grid(row=4, column=0, columnspan=2, sticky='w', pady=(5, 0))
        bar = ttk.Frame(frame)
        self.bar = bar
        bar.pack(fill='x', pady=(3, 7))
        self.button = ttk.Button(bar, text='开始整理', command=self.start)
        self.button.pack(side='right')
        self.cancel_button = ttk.Button(bar, text='取消当前任务', command=self.cancel, state='disabled')
        self.cancel_button.pack(side='right', padx=8)
        ttk.Label(bar, textvariable=self.status).pack(side='left')
        self.progress = ProgressList(frame)
        self.progress.pack(fill='x', pady=(0, 8))
        self.progress.canvas.configure(height=32)
        self.progress.insert('', 'end', iid='document', values=('等待中', '请选择文稿'))
        self.log = tk.Text(frame, height=10, wrap='word', state='disabled', font=('Microsoft YaHei UI', 9))
        self.log.pack(fill='both', expand=True)
        ttk.Label(frame, text='语义整理支持断点续跑；原始文件不会修改。模型结果需要人工核对。').pack(anchor='w', pady=(8, 0))
        self.after(150, self.poll)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.tray.start()

    def toggle_model(self):
        if self.semantic.get():
            self.model_box.pack(fill='x', pady=(2, 8), before=self.bar)
            self.geometry('790x700')
        else:
            self.model_box.pack_forget()
            self.geometry('790x570')

    def path_row(self, parent, title, var, command):
        ttk.Label(parent, text=title).pack(anchor='w')
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=(3, 9))
        ttk.Entry(row, textvariable=var).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='浏览…', command=command).pack(side='left', padx=(8, 0))

    def pick_file(self):
        p = filedialog.askopenfilename(initialdir=str(ROOT / '输出文稿'), filetypes=[('文稿文件', '*.txt *.json'), ('所有文件', '*.*')])
        if p:
            self.src.set(p)

    def pick_folder(self):
        p = filedialog.askdirectory()
        if p:
            self.dst.set(p)

    def start(self):
        if self.running:
            return
        src, dst = self.src.get().strip(), self.dst.get().strip()
        if not src or not dst:
            messagebox.showerror('缺少文件', '请选择已有文稿和输出文件夹。')
            return
        if self.semantic.get() and (not self.url.get().strip() or not self.model.get().strip()):
            messagebox.showerror('缺少配置', '启用语义整理时，请填写 API 地址和模型名称。')
            return
        args = [sys.executable, '-u', str(ROOT / 'postprocess.py'), src, dst]
        if self.semantic.get():
            args += ['--base', self.url.get().strip(), '--model', self.model.get().strip()]
        key = self.key.get() if self.semantic.get() else ''
        self.running = True
        self.cancel_event = threading.Event()
        self.button.configure(state='disabled')
        self.cancel_button.configure(state='normal')
        self.progress.update_row('document', status='准备中', path=src, percent=None, phase='organize', done=0, total=1)
        self.status.set('正在整理；关闭窗口可转入后台')
        threading.Thread(target=self.run, args=(args, key, self.cancel_event), daemon=True).start()

    def run(self, args, key, cancel_event):
        try:
            env = os.environ.copy()
            env['PYTHONUTF8'] = '1'
            env['TRANSCRIPT_GUI_PROGRESS'] = '1'
            env['TRANSCRIPT_API_KEY'] = key
            process = subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.events.put(('started', process))
            if cancel_event.is_set():
                self.stop_process(process)
            log_path = ROOT / '运行日志' / ('organizer_' + datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:8] + '.log')
            self.events.put(('line', f'完整日志：{log_path}'))
            code, _ = consume_output(process, lambda value: self.latest_progress.put('document', value),
                                     self.queue_log, log_path)
            self.events.put(('done', code))
        except Exception as exc:
            self.events.put(('line', str(exc)))
            self.events.put(('done', -1))

    def queue_log(self, level, line):
        if len(line) > 4000:
            line = line[:4000] + ' …（本行过长，完整内容见日志文件）'
        try:
            (self.critical_logs if level in ('WARNING', 'ERROR') else self.log_events).put_nowait(f'[{level}] {line}')
        except queue.Full:
            with self.log_lock:
                self.log_dropped += 1

    def stop_process(self, process):
        try:
            terminate_tree(process)
        except Exception as exc:
            self.events.put(('line', f'取消任务失败：{exc}'))

    def cancel(self):
        if not self.running or self.cancel_event.is_set():
            return
        if self.process is not None and self.process.poll() is not None:
            self.status.set('任务已结束，正在更新状态')
            return
        self.cancel_event.set()
        self.cancel_button.configure(state='disabled')
        self.status.set('正在取消当前任务……')
        if self.process is not None:
            threading.Thread(target=self.stop_process, args=(self.process,), daemon=True).start()

    def poll(self):
        for key, value in self.latest_progress.pop_all().items():
            self.progress.update_row(key, **value)
        try:
            deadline = time.monotonic() + .008
            for _ in range(30):
                if time.monotonic() >= deadline:
                    break
                kind, value = self.events.get_nowait()
                if kind == 'line':
                    self.append_logs([value])
                elif kind == 'tray_ready':
                    self.tray_ready = True
                elif kind == 'tray_show':
                    self.show_window()
                elif kind == 'tray_exit':
                    self.exit_application()
                elif kind == 'tray_error':
                    self.tray_ready = False
                    if not self.exiting:
                        self.append_logs([f'托盘图标不可用：{value}。关闭窗口时不会转入后台。'])
                        if self.tray_hidden:
                            self.show_window()
                            messagebox.showwarning('托盘图标不可用', '托盘图标已停止，窗口已恢复；请保持窗口打开以继续处理。')
                elif kind == 'tray_stopped':
                    self.destroy()
                    return
                elif kind == 'started':
                    self.process = value
                    if self.cancel_event.is_set() and value.poll() is None:
                        threading.Thread(target=self.stop_process, args=(value,), daemon=True).start()
                elif kind == 'done':
                    last = self.latest_progress.pop('document')
                    if last:
                        self.progress.update_row('document', **last)
                    self.process = None
                    self.running = False
                    self.button.configure(state='normal')
                    self.cancel_button.configure(state='disabled')
                    cancelled = self.cancel_event.is_set()
                    self.progress.update_row('document', status='已取消' if cancelled else ('完成' if value == 0 else '失败'), phase='cancelled' if cancelled else ('complete' if value == 0 else 'failed'))
                    self.status.set('任务已取消' if cancelled else ('整理完成' if value == 0 else '处理失败，请查看日志；重试可继续'))
                    if self.close_after_cancel:
                        self.finish_exit()
                        continue
                    if self.tray_hidden:
                        self.tray.notify('文稿整理完成。点击托盘图标查看结果。' if value == 0 and not cancelled else '文稿整理未完成，点击托盘图标查看详情。')
                    elif value == 0 and not cancelled:
                        messagebox.showinfo('完成', '整理完成。具体保存位置显示在下方日志中。')
        except queue.Empty:
            pass
        lines = []
        for source in (self.critical_logs, self.log_events):
            for _ in range(50):
                try:
                    lines.append(source.get_nowait())
                except queue.Empty:
                    break
        with self.log_lock:
            dropped, self.log_dropped = self.log_dropped, 0
        if dropped:
            lines.append(f'（日志输出过快，省略 {dropped} 条界面日志，完整内容见日志文件）')
        self.append_logs(lines)
        self.after(150, self.poll)

    def append_logs(self, lines):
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
        if self.running:
            if self.tray_ready:
                self.tray_hidden = True
                self.withdraw()
                self.tray.notify('文稿仍在后台整理。点击托盘图标可重新打开窗口。')
            else:
                messagebox.showwarning('托盘暂不可用', '无法安全转入后台，请保持窗口打开，或等待托盘图标出现后重试。')
            return
        self.exit_application()

    def exit_application(self):
        if self.exiting:
            return
        if self.running:
            if self.tray_hidden:
                self.show_window()
            if not messagebox.askyesno('任务正在运行', '退出程序会中止当前任务。确定退出吗？已完成的语义块会保留。'):
                return
            self.close_after_cancel = True
            self.cancel()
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
                self.events.put(('tray_stopped', None))
        threading.Thread(target=stop_tray, daemon=True).start()
        self.after(5000, self.destroy)


if __name__ == '__main__':
    Organizer().mainloop()
