"""Windows online installer with actionable manual recovery."""
import argparse
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'app'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

class DownloadError(RuntimeError):
    def __init__(self, message, links):
        super().__init__(message)
        self.links = links


MODELS = [
    ('punc_ct-transformer_cn-en-common-vocab471067-large', '标点模型'),
    ('speech_campplus_sv_zh-cn_16k-common', '说话人模型'),
    ('speech_fsmn_vad_zh-cn-16k-common-pytorch', '语音活动检测模型'),
    ('speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch', '语音识别模型'),
]
PYPI_URL = 'https://pypi.org/'
TORCH_URL = 'https://download.pytorch.org/whl/cu124/'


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
    for name in ('app.py','gui_support.py','log_pipeline.py','organizer_gui.py','postprocess.py','progress_list.py','tray.py','worker.py','启动文稿提取.bat','启动文稿整理.bat','使用说明.txt','requirements-lock.txt','README.md','THIRD_PARTY.md','LICENSE'):
        shutil.copy2(SOURCE/name,stage/name)
    shutil.copytree(SOURCE/'third_party_licenses',stage/'third_party_licenses',dirs_exist_ok=True)
    run_command([str(stage/'runtime/python.exe'),'-m','venv',str(stage/'.venv')],report,600)

def online(stage, report, manual_dir=None):
    py=str(stage/'.venv/Scripts/python.exe')
    report('联网安装经过验证的 Python 依赖；必要时会从手动下载目录查找 wheel 包……')
    cmd=[py,'-m','pip','install','--no-cache-dir','--timeout','12','--retries','1',
         '--index-url','https://pypi.org/simple','--extra-index-url',TORCH_URL,
         '-r',str(stage/'requirements-lock.txt')]
    if manual_dir:
        cmd.extend(['--find-links',str(Path(manual_dir)/'wheels')])
    try:
        run_command(cmd,report,3600)
    except Exception as exc:
        raise DownloadError(
            'Python 依赖下载或安装失败。请查看下方详细错误以确定缺少的包。\n'
            '可在可联网的同架构 Windows/Python 3.11 电脑上使用安装包中的 requirements-lock.txt 下载 wheel，'
            '放入手动目录的 wheels 子目录，然后选择该目录重试。\n'
            '下载命令：python -m pip wheel -r requirements-lock.txt --wheel-dir wheels '
            '--extra-index-url https://download.pytorch.org/whl/cu124\n\n' + str(exc),
            [('Python 包索引（PyPI）',PYPI_URL),('PyTorch CUDA 12.4 安装包',TORCH_URL)]) from exc
    for model, label in MODELS:
        report('准备'+label+'：'+model)
        cmd=[py,str(HERE/'download_models.py'),str(stage),'--model',model]
        if manual_dir:
            cmd.extend(['--manual-dir',str(manual_dir)])
        try:
            run_command(cmd,report,3600)
        except Exception as exc:
            url='https://modelscope.cn/models/iic/'+model
            raise DownloadError(
                label+'下载或安装失败：'+model+'\n'
                '请打开模型页面获取完整模型仓库（包括权重、config.yaml 和其他文件），'
                '放入手动目录的 models/iic--'+model+' 文件夹，再选择手动目录重试。'
                '也可以使用安装包中的“手动下载说明.txt”。\n\n'+str(exc),[(label+'下载页面',url)]) from exc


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

def install(target, create_shortcut, report, manual_dir=None):
    target=Path(target).expanduser().resolve()
    if target.exists():raise FileExistsError('安装目录已存在，请选择不存在的新目录：'+str(target))
    if manual_dir and not Path(manual_dir).is_dir():raise FileNotFoundError('手动下载目录不存在：'+str(manual_dir))
    target.parent.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(target.parent).free < 12*1024**3:raise RuntimeError('可用磁盘空间不足，建议至少预留 12 GB。')
    target.mkdir()
    success=False
    try:
        prepare(target,report)
        online(target,report,manual_dir)
        verify(target,report)
        success=True
        if create_shortcut:
            try:shortcut(target,report)
            except Exception as exc:report('安装成功，但桌面快捷方式创建失败：'+str(exc))
        report('安装完成：'+str(target))
    finally:
        if not success and target.exists():
            shutil.rmtree(target,ignore_errors=True)
            if target.exists():report('部分安装文件被占用，请稍后手动删除：'+str(target))

def gui():
    import tkinter as tk
    from tkinter import filedialog,messagebox,ttk
    root=tk.Tk();root.title('视频文稿提取 - 安装程序');root.geometry('750x480')
    parent=tk.StringVar(value=str(Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'Programs'))
    manual=tk.StringVar(value=''); events=queue.Queue(); running=[False]
    frame=ttk.Frame(root,padding=18);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='安装视频文稿提取',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w')
    ttk.Label(frame,text='联网下载依赖和模型；如下载失败，可使用手动下载目录后重试。').pack(anchor='w',pady=8)
    line=ttk.Frame(frame);line.pack(fill='x');ttk.Entry(line,textvariable=parent).pack(side='left',fill='x',expand=True)
    def choose():
        chosen=filedialog.askdirectory(initialdir=parent.get(),title='选择安装位置')
        if chosen:parent.set(chosen)
    ttk.Button(line,text='浏览…',command=choose).pack(side='left',padx=8)
    manual_line=ttk.Frame(frame);manual_line.pack(fill='x',pady=8)
    ttk.Label(manual_line,text='手动下载目录（可选）：').pack(side='left')
    ttk.Entry(manual_line,textvariable=manual).pack(side='left',fill='x',expand=True)
    def choose_manual():
        chosen=filedialog.askdirectory(title='选择包含 wheels / models 子目录的手动下载目录')
        if chosen:manual.set(chosen)
    ttk.Button(manual_line,text='浏览…',command=choose_manual).pack(side='left',padx=8)
    log=tk.Text(frame,height=15,state='disabled',wrap='word');log.pack(fill='both',expand=True)
    def add(text):
        log.config(state='normal');log.insert('end',text+'\n');log.see('end');log.config(state='disabled')
    def run():
        if running[0]:return
        target=Path(parent.get())/'视频文稿提取';manual_dir=manual.get().strip() or None;running[0]=True;button.config(state='disabled')
        def work():
            try:install(target,True,lambda msg:events.put(('log',msg)),manual_dir);events.put(('done',str(target)))
            except Exception as exc:events.put(('error',exc))
        threading.Thread(target=work,daemon=True).start()
    button=ttk.Button(frame,text='开始安装',command=run);button.pack(anchor='e',pady=8)
    def poll():
        try:
            for _ in range(50):
                kind,value=events.get_nowait()
                if kind=='log':add(value)
                elif kind=='done':running[0]=False;messagebox.showinfo('安装完成','安装完成。请查看日志中的桌面快捷方式状态。\n'+value);root.destroy();return
                elif kind=='error':
                    running[0]=False;button.config(state='normal');add('安装失败：'+str(value))
                    if isinstance(value,DownloadError):
                        import webbrowser
                        dialog=tk.Toplevel(root);dialog.title('下载失败及手动处理');dialog.geometry('720x480');dialog.transient(root)
                        ttk.Label(dialog,text='请根据错误信息下载缺失资源，然后选择手动下载目录并重试。',wraplength=680).pack(anchor='w',padx=12,pady=8)
                        detail=tk.Text(dialog,wrap='word',height=15);detail.pack(fill='both',expand=True,padx=12);detail.insert('1.0',str(value));detail.config(state='disabled')
                        for title,url in value.links:
                            ttk.Button(dialog,text='打开：'+title,command=lambda u=url:webbrowser.open(u)).pack(anchor='w',padx=12,pady=2)
                        ttk.Button(dialog,text='关闭',command=dialog.destroy).pack(pady=6)
                    else:messagebox.showerror('安装失败',str(value))
        except queue.Empty:pass
        root.after(150,poll)
    def close():
        if running[0]:messagebox.showwarning('安装进行中','请等待安装完成，避免留下不完整文件。');return
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);root.after(150,poll);root.mainloop()

if __name__=='__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser=argparse.ArgumentParser();parser.add_argument('--target');parser.add_argument('--no-shortcut',action='store_true');parser.add_argument('--manual-dir');args=parser.parse_args()
    if args.target:
        install(args.target,not args.no_shortcut,lambda msg:print(msg,flush=True),args.manual_dir)
    else:gui()
