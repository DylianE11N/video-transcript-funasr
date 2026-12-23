"""Build a compact Windows online installer; never bundles models or packages."""
import argparse
import hashlib
import os
import shutil
import zipfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--project-root', type=Path, required=True, help='含 Python runtime 的项目目录')
parser.add_argument('--output', type=Path, required=True, help='新的空发行目录')
args = parser.parse_args()
source = Path(__file__).resolve().parent
runtime = args.project_root.resolve() / 'runtime'
dest = args.output.resolve()
if not (runtime / 'python.exe').is_file():
    raise FileNotFoundError('缺少 Python 运行环境：' + str(runtime))
if dest.exists() and any(dest.iterdir()):
    raise FileExistsError('发行目录必须为空：' + str(dest))
dest.mkdir(parents=True, exist_ok=True)
staging = dest / '安装程序'
staging.mkdir()
with zipfile.ZipFile(staging / 'runtime.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for root, dirs, names in os.walk(runtime):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        for name in names:
            path = Path(root) / name
            rel = path.relative_to(runtime)
            if rel.parts[0] in ('Doc', 'Tools', 'include', 'libs') or rel.parts[:2] == ('Lib', 'test') or name.endswith(('.pyc', '.pyo')):
                continue
            archive.write(path, rel.as_posix())
for name in ('一键安装.bat', 'install.ps1', 'install.py', 'shortcut.ps1', 'download_models.py', '手动下载说明.txt', 'requirements-lock.txt'):
    shutil.copy2(source / name, staging / name)
app = staging / 'app'
app.mkdir()
for name in ('app.py', 'gui_support.py', 'log_pipeline.py', 'organizer_gui.py', 'postprocess.py', 'progress_list.py', 'tray.py', 'worker.py', '启动文稿提取.bat', '启动文稿整理.bat', '使用说明.txt', 'requirements-lock.txt', 'README.md', 'THIRD_PARTY.md', 'LICENSE'):
    shutil.copy2(source / name, app / name)
shutil.copytree(source / 'third_party_licenses', app / 'third_party_licenses')
output = dest / 'installer.zip'
with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for path in staging.rglob('*'):
        if path.is_file():
            archive.write(path, path.relative_to(staging).as_posix())
digest = hashlib.sha256(output.read_bytes()).hexdigest()
(dest / 'installer.zip.sha256').write_text(digest + '  installer.zip\n', encoding='ascii')
print('完成：', output, '大小：', output.stat().st_size, 'bytes', flush=True)
