"""Windows installer: online tested dependencies first, bundled offline fallback."""
import argparse
import bisect
import hashlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'app'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

class PartsReader(io.RawIOBase):
    def __init__(self, parts):
        super().__init__(); self.paths=parts; self.ends=[]; n=0
        for p in parts:
            n += p.stat().st_size; self.ends.append(n)
        self.pos=0; self.current=-1; self.handle=None
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        new = offset if whence==0 else (self.pos+offset if whence==1 else self.ends[-1]+offset)
        if new < 0: raise ValueError('negative seek')
        self.pos = new; return new
    def readinto(self, target):
        view=memoryview(target); done=0
        while view and self.pos < self.ends[-1]:
            i=bisect.bisect_right(self.ends,self.pos)
            if i != self.current:
                if self.handle:self.handle.close()
                self.handle=self.paths[i].open('rb');self.current=i
            start=0 if i==0 else self.ends[i-1]
            self.handle.seek(self.pos-start)
            n=self.handle.readinto(view[:min(len(view),self.ends[i]-self.pos)])
            if not n: raise OSError('离线分卷读取中断')
            self.pos+=n;done+=n;view=view[n:]
        return done
    def close(self):
        if self.handle:self.handle.close();self.handle=None
        super().close()

def locate_parts(report):
    for folder in (HERE, HERE.parent):
        manifest=folder/'offline-manifest.json'
        if manifest.is_file():
            info=json.loads(manifest.read_text(encoding='utf-8'))
            if info.get('version') != 1 or not info.get('parts'): raise ValueError('离线资源清单格式不正确')
            parts=[]
            for item in info['parts']:
                name=item['name']
                if Path(name).name != name or not name.startswith('offline.part'):raise ValueError('离线资源文件名不合法')
                path=folder/name
                if not path.is_file() or path.stat().st_size!=item['size']:raise FileNotFoundError(f'缺少或损坏离线文件：{path}')
                report('正在校验 '+name+'……')
                digest=hashlib.sha256()
                with path.open('rb') as f:
                    for data in iter(lambda:f.read(4*1024*1024),b''):digest.update(data)
                if digest.hexdigest()!=item['sha256']:raise ValueError(f'离线文件校验失败：{name}')
                parts.append(path)
            return parts
    raise FileNotFoundError('没有找到 offline-manifest.json 和完整分卷。请将它们放在安装程序目录或其上一级目录。')

def safe_extract(archive, destination):
    dest=destination.resolve()
    for info in archive.infolist():
        if info.is_dir():continue
        target=(dest/info.filename).resolve()
        if dest not in target.parents:raise ValueError('压缩包含有非法路径：'+info.filename)
        target.parent.mkdir(parents=True,exist_ok=True)
        with archive.open(info) as src, target.open('wb') as out:shutil.copyfileobj(src,out,1024*1024)

def run_command(cmd, report, timeout=3600):
    report('执行：'+Path(cmd[0]).name+' '+(' '.join(cmd[1:3])))
    env=os.environ.copy();env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env=env,creationflags=CREATE_NO_WINDOW)
    tail=[]; timed_out=threading.Event()
    def expire():
        timed_out.set()
        try: proc.kill()
        except OSError: pass
    timer=threading.Timer(timeout, expire);timer.daemon=True;timer.start()
    try:
        for line in proc.stdout:
            tail.append(line.rstrip());tail=tail[-30:]
            if line.strip():report(line.rstrip()[:500])
        code=proc.wait()
    finally:
        timer.cancel();proc.stdout.close()
    if timed_out.is_set():raise TimeoutError('下载或安装超时')
    if code:raise RuntimeError('命令失败，退出代码 '+str(code)+'\n'+'\n'.join(tail[-8:]))

def prepare(stage, report):
    report('配置独立 Python 运行环境……')
    with zipfile.ZipFile(HERE/'runtime.zip') as z:safe_extract(z,stage/'runtime')
    for name in ('app.py','gui_support.py','log_pipeline.py','organizer_gui.py','postprocess.py','progress_list.py','tray.py','worker.py','启动文稿提取.bat','启动文稿整理.bat','使用说明.txt','requirements-lock.txt','README.md','THIRD_PARTY.md'):
        shutil.copy2(SOURCE/name,stage/name)
    shutil.copytree(SOURCE/'third_party_licenses',stage/'third_party_licenses',dirs_exist_ok=True)
    run_command([str(stage/'runtime/python.exe'),'-m','venv',str(stage/'.venv')],report,600)

def offline(stage, report):
    parts=locate_parts(report)
    report('从离线分卷安装 Python 依赖及识别模型……')
    with io.BufferedReader(PartsReader(parts),buffer_size=1024*1024) as reader:
        with zipfile.ZipFile(reader) as archive:
            entries=archive.infolist();total=len(entries)
            for index,info in enumerate(entries,1):
                if info.is_dir():continue
                name=Path(info.filename)
                if not name.parts or name.parts[0] not in ('site-packages','models'):raise ValueError('未知离线包内容：'+info.filename)
                base=stage/'.venv/Lib' if name.parts[0]=='site-packages' else stage
                dest=(base/name).resolve()
                if base.resolve() not in dest.parents:raise ValueError('非法离线包路径：'+info.filename)
                dest.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(info) as src,dest.open('wb') as out:shutil.copyfileobj(src,out,1024*1024)
                if index%1000==0:report(f'已安装离线文件 {index}/{total}')

def online(stage, report):
    report('尝试联网获取已验证版本的依赖……')
    import urllib.request
    with urllib.request.urlopen('https://pypi.org/simple/pip/',timeout=8) as response:
        if response.status != 200: raise OSError('无法连接依赖源')
    py=str(stage/'.venv/Scripts/python.exe')
    run_command([py,'-m','pip','install','--no-cache-dir','--timeout','12','--retries','1',
                 '--index-url','https://pypi.org/simple','--extra-index-url','https://download.pytorch.org/whl/cu124',
                 '-r',str(stage/'requirements-lock.txt')],report,1800)
    report('尝试联网获取识别模型……')
    run_command([py,str(HERE/'download_models.py'),str(stage)],report)

def verify(stage, report):
    report('检查安装的 Python、模型、FFmpeg 和界面依赖……')
    script='import sys,torch,funasr,modelscope,tkinter,tkinterdnd2,pystray,PIL,imageio_ffmpeg; print("Python",sys.version.split()[0],"Torch",torch.__version__,"FFmpeg",imageio_ffmpeg.get_ffmpeg_exe())'
    run_command([str(stage/'.venv/Scripts/python.exe'),'-c',script],report,600)
    folders=[p for p in (stage/'models/models').glob('iic--*/snapshots/master/config.yaml')]
    if len(folders)!=4:raise RuntimeError(f'模型不完整，仅找到 {len(folders)}/4 个配置文件')
    for model in folders:
        if not any(model.parent.glob('*.pt')) and not any(model.parent.glob('*.bin')):raise RuntimeError('模型权重缺失：'+str(model.parent))

def shortcut(target, report):
    desktop=Path(os.path.join(os.environ.get('USERPROFILE',''),'Desktop'))
    # OneDrive and redirected desktops must be resolved by Windows Shell.
    script="[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); [Environment]::GetFolderPath('DesktopDirectory')"
    value=subprocess.check_output(['powershell.exe','-NoProfile','-Command',script],encoding='utf-8',errors='replace',creationflags=CREATE_NO_WINDOW).strip()
    if value: desktop=Path(value)
    desktop.mkdir(parents=True,exist_ok=True)
    path=desktop/'视频文稿提取.lnk'; index=2
    while path.exists():path=desktop/f'视频文稿提取 ({index}).lnk';index+=1
    cmd=['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(HERE/'shortcut.ps1'),
         '-LinkPath',str(path),'-Target',str(target/'.venv/Scripts/pythonw.exe'),
         '-Arguments','"'+str(target/'app.py')+'"','-WorkingDirectory',str(target)]
    subprocess.run(cmd,check=True,creationflags=CREATE_NO_WINDOW)
    report('桌面快捷方式：'+str(path))

def remove_offline_downloads(report):
    # Remove only explicitly identified release parts after successful installation.
    for folder in (HERE, HERE.parent):
        manifest=folder/'offline-manifest.json'
        if not manifest.is_file():
            continue
        try:
            info=json.loads(manifest.read_text(encoding='utf-8'))
            names=[item['name'] for item in info['parts']]
            if info.get('version') != 1 or not names or any(not re.fullmatch(r'offline\.part\d{3}', name) for name in names):
                raise ValueError('分卷清单不合法')
            for name in names:
                path=folder/name
                if path.is_file():path.unlink()
            manifest.unlink()
            report('已删除下载的离线分卷和清单。')
        except Exception as exc:
            report('部分离线分卷未能删除，可手动删除：'+str(exc))
        return


def remove_tree_retry(path):
    for attempt in range(8):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.5 * (attempt + 1))


def install(target, force_offline, create_shortcut, report, delete_downloads=True):
    target=Path(target).expanduser().resolve()
    if target.exists():raise FileExistsError('安装目录已存在，请选择不存在的新目录：'+str(target))
    target.parent.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(target.parent).free < 12*1024**3:raise RuntimeError('可用磁盘空间不足，建议至少预留 12 GB。')
    stage=target
    # Create exclusively before touching anything, so an existing user folder is never overwritten.
    stage.mkdir()
    success=False
    try:
        prepare(stage,report)
        if not force_offline:
            try:
                online(stage,report);verify(stage,report)
            except Exception as exc:
                report('联网安装未成功，将切换离线资源：'+str(exc))
                for name in ('.venv','models','model_download_cache'):
                    candidate=stage/name
                    if candidate.exists():remove_tree_retry(candidate)
                prepare(stage,report);offline(stage,report);verify(stage,report)
        else:
            offline(stage,report);verify(stage,report)
        success=True
        if create_shortcut:
            try:shortcut(target,report)
            except Exception as exc:report('安装成功，但桌面快捷方式创建失败：'+str(exc))
        report('安装完成：'+str(target))
        if delete_downloads:
            remove_offline_downloads(report)
        else:
            report('已保留下载的离线分卷。')
        report('临时安装文件已清理。')
    finally:
        if not success and stage.exists():
            shutil.rmtree(stage,ignore_errors=True)
            if stage.exists():report('部分临时安装文件被系统占用，请稍后手动删除：'+str(stage))

def gui():
    import tkinter as tk
    from tkinter import filedialog,messagebox,ttk
    root=tk.Tk();root.title('视频文稿提取 - 安装程序');root.geometry('750x480')
    parent=tk.StringVar(value=str(Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'Programs'))
    offline_var=tk.BooleanVar(value=False); delete_var=tk.BooleanVar(value=True); events=queue.Queue(); running=[False]
    frame=ttk.Frame(root,padding=18);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='安装视频文稿提取',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w')
    ttk.Label(frame,text='安装到所选文件夹下的“视频文稿提取”；联网失败时自动使用离线分卷。').pack(anchor='w',pady=8)
    line=ttk.Frame(frame);line.pack(fill='x');ttk.Entry(line,textvariable=parent).pack(side='left',fill='x',expand=True)
    def choose():
        chosen=filedialog.askdirectory(initialdir=parent.get(),title='选择安装位置')
        if chosen:parent.set(chosen)
    ttk.Button(line,text='浏览…',command=choose).pack(side='left',padx=8)
    ttk.Checkbutton(frame,text='仅使用离线资源（无网络时勾选）',variable=offline_var).pack(anchor='w',pady=(8, 1))
    ttk.Checkbutton(frame,text='安装成功后删除下载的离线分卷（取消勾选可保留，以便重新安装）',variable=delete_var).pack(anchor='w',pady=(1, 8))
    log=tk.Text(frame,height=15,state='disabled',wrap='word');log.pack(fill='both',expand=True)
    def add(text):
        log.config(state='normal');log.insert('end',text+'\n');log.see('end');log.config(state='disabled')
    def run():
        if running[0]:return
        target=Path(parent.get())/'视频文稿提取';use_offline=offline_var.get();delete_downloads=delete_var.get();running[0]=True;button.config(state='disabled')
        def work():
            try:install(target,use_offline,True,lambda msg:events.put(('log',msg)),delete_downloads);events.put(('done',str(target)))
            except Exception as exc:events.put(('error',str(exc)))
        threading.Thread(target=work,daemon=True).start()
    button=ttk.Button(frame,text='开始安装',command=run);button.pack(anchor='e',pady=8)
    def poll():
        try:
            for _ in range(50):
                kind,value=events.get_nowait()
                if kind=='log':add(value)
                elif kind=='done':running[0]=False;messagebox.showinfo('安装完成','安装完成。请查看日志中的桌面快捷方式状态。\n'+value);root.destroy();return
                elif kind=='error':running[0]=False;button.config(state='normal');add('安装失败：'+value);messagebox.showerror('安装失败',value)
        except queue.Empty:pass
        root.after(150,poll)
    def close():
        if running[0]:messagebox.showwarning('安装进行中','请等待安装完成，避免留下不完整文件。');return
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);root.after(150,poll);root.mainloop()

if __name__=='__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser=argparse.ArgumentParser();parser.add_argument('--offline',action='store_true');parser.add_argument('--target');parser.add_argument('--no-shortcut',action='store_true');parser.add_argument('--keep-downloads',action='store_true');args=parser.parse_args()
    if args.target:
        install(args.target,args.offline,not args.no_shortcut,lambda msg:print(msg,flush=True),not args.keep_downloads)
    else:gui()
