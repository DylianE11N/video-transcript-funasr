"""Create local Windows release artifacts from the tested project environment."""
import os,sys,zipfile,hashlib,json,time,argparse
from pathlib import Path
parser=argparse.ArgumentParser()
parser.add_argument('--project-root', type=Path, help='含 .venv、runtime 和 models 的项目目录')
parser.add_argument('--output', type=Path, help='新的空发行目录')
args=parser.parse_args()
script_dir=Path(__file__).resolve().parent
ROOT=(args.project_root or (script_dir if (script_dir/'.venv').is_dir() else script_dir.parents[1])).resolve()
DEST=(args.output or ROOT/'上传github'/'发行版').resolve()
MAX=1400*1024*1024
class SplitWriter:
 def __init__(self): self.pos=0;self.index=-1;self.file=None;self.parts=[]
 def tell(self):return self.pos
 def write(self,data):
  count=len(data); view=memoryview(data)
  while view:
   if self.file is None or self.pos%MAX==0:
    if self.file:self.file.close()
    self.index+=1;p=DEST/f'offline.part{self.index:03d}';self.parts.append(p);self.file=p.open('wb')
   take=min(len(view),MAX-self.pos%MAX);self.file.write(view[:take]);self.pos+=take;view=view[take:]
  return count
 def flush(self):
  if self.file:self.file.flush()
 def close(self):
  if self.file:self.file.close();self.file=None

def files(root):
 for here,dirs,names in os.walk(root):
  dirs[:]=[d for d in dirs if d!='__pycache__']
  for name in names:
   if name.endswith(('.pyc','.pyo')):continue
   p=Path(here)/name
   if p.is_file():yield p

DEST.mkdir(parents=True,exist_ok=True)
if list(DEST.glob('offline.part*')) or (DEST/'offline-manifest.json').exists():
 raise FileExistsError('发行目录已有离线分卷，请指定新的空目录，避免覆盖。')
for name in ('.venv/Lib/site-packages','runtime','models/models'):
 if not (ROOT/name).is_dir():raise FileNotFoundError('缺少构建材料：'+str(ROOT/name))
tmp=DEST/'安装程序';tmp.mkdir(exist_ok=True)
print('Packaging portable Python runtime...',flush=True)
with zipfile.ZipFile(tmp/'runtime.zip','w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
 for p in files(ROOT/'runtime'):
  rel=p.relative_to(ROOT/'runtime')
  if rel.parts[0] in ('Doc','Tools','include','libs'):continue
  if rel.parts[:2]==('Lib','test'):continue
  z.write(p,rel.as_posix())
print('Packaging offline Python packages and models...',flush=True)
w=SplitWriter();start=time.monotonic();count=0
with zipfile.ZipFile(w,'w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
 for base,prefix in [(ROOT/'.venv/Lib/site-packages','site-packages'),(ROOT/'models/models','models/models')]:
  for p in files(base):
   z.write(p,(Path(prefix)/p.relative_to(base)).as_posix());count+=1
   if count%1000==0:print('files',count,'compressed MB',int(w.tell()/1024**2),'seconds',int(time.monotonic()-start),flush=True)
w.close()
manifest=[]
for part in w.parts:
 h=hashlib.sha256()
 with part.open('rb') as f:
  for chunk in iter(lambda:f.read(4*1024*1024),b''):h.update(chunk)
 manifest.append({'name':part.name,'size':part.stat().st_size,'sha256':h.hexdigest()})
(DEST/'offline-manifest.json').write_text(json.dumps({'version':1,'parts':manifest},indent=2),encoding='utf-8')
print('DONE',count,'parts',len(w.parts),'size',w.tell(),flush=True)
