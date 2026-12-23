import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import install

class InstallerTests(unittest.TestCase):
 def test_split_zip(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);zpath=root/'a.zip'
   with zipfile.ZipFile(zpath,'w') as z:z.writestr('models/example.txt','test')
   raw=zpath.read_bytes();parts=[]
   for i in range(0,len(raw),13):
    p=root/f'part{i}';p.write_bytes(raw[i:i+13]);parts.append(p)
   with io.BufferedReader(install.PartsReader(parts)) as r:
    with zipfile.ZipFile(r) as z:install.safe_extract(z,root/'output')
   self.assertEqual((root/'output/models/example.txt').read_text(),'test')
 def test_only_delete_named_release_parts(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'offline.part000').write_text('x');(root/'other.txt').write_text('keep')
   (root/'offline-manifest.json').write_text(json.dumps({'version':1,'parts':[{'name':'offline.part000'}]}))
   with mock.patch.object(install,'HERE',root):install.remove_offline_downloads(lambda x:None)
   self.assertFalse((root/'offline.part000').exists());self.assertTrue((root/'other.txt').exists())
 def test_online_failure_uses_offline_and_never_overwrites(self):
  calls=[]
  def prepare(stage,report):calls.append('prepare');(stage/'.venv').mkdir()
  def online(stage,report):calls.append('online');raise OSError('offline')
  def offline(stage,report):calls.append('offline')
  def verify(stage,report):calls.append('verify')
  with tempfile.TemporaryDirectory() as d, mock.patch.object(install,'prepare',prepare), mock.patch.object(install,'online',online), mock.patch.object(install,'offline',offline), mock.patch.object(install,'verify',verify):
   root=Path(d);target=root/'new';install.install(target,False,False,lambda x:None,False)
   self.assertEqual(calls,['prepare','online','prepare','offline','verify'])
   existing=root/'exists';existing.mkdir();(existing/'keep').write_text('keep')
   with self.assertRaises(FileExistsError):install.install(existing,False,False,lambda x:None,False)
   self.assertEqual((existing/'keep').read_text(),'keep')

if __name__=='__main__':unittest.main()
