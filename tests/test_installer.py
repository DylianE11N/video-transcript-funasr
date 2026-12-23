import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install
import download_models


class InstallerTests(unittest.TestCase):
    def test_model_failure_identifies_exact_model_and_link(self):
        calls=[]
        def run(cmd, report, timeout=0):
            calls.append(cmd)
            if '--model' in cmd:
                raise RuntimeError('connection refused')
        with tempfile.TemporaryDirectory() as d, mock.patch.object(install, 'run_command', run):
            with self.assertRaises(install.DownloadError) as caught:
                install.online(Path(d), lambda _: None, Path(d)/'manual')
            self.assertIn(install.MODELS[0][0], str(caught.exception))
            self.assertIn(install.MODELS[0][0], caught.exception.links[0][1])
            self.assertIn('--find-links', calls[0])
            self.assertIn('--manual-dir', calls[1])

    def test_dependency_failure_includes_links_and_cause(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(install, 'run_command', side_effect=RuntimeError('missing-package')):
            with self.assertRaises(install.DownloadError) as caught:
                install.online(Path(d), lambda _: None)
            self.assertIn('missing-package', str(caught.exception))
            self.assertEqual(len(caught.exception.links), 2)

    def test_failed_install_cleans_new_target_and_preserves_manual_data(self):
        def prepare(stage, report): (stage/'partial').write_text('partial')
        with tempfile.TemporaryDirectory() as d, mock.patch.object(install, 'prepare', prepare), mock.patch.object(install, 'online', side_effect=RuntimeError('failure')):
            root=Path(d); manual=root/'manual';manual.mkdir();(manual/'keep').write_text('keep')
            target=root/'target'
            with self.assertRaises(RuntimeError): install.install(target, False, lambda _: None, manual)
            self.assertFalse(target.exists()); self.assertEqual((manual/'keep').read_text(),'keep')
            target.mkdir();(target/'keep').write_text('safe')
            with self.assertRaises(FileExistsError): install.install(target, False, lambda _: None, manual)
            self.assertEqual((target/'keep').read_text(),'safe')

    def test_manual_model_requires_config_and_weights_and_copies_all(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source';source.mkdir();dest=root/'out'
            (source/'config.yaml').write_text('config')
            with self.assertRaises(ValueError): download_models.copy_model(source,dest)
            (source/'model.pt').write_text('version https://git-lfs.github.com/spec/v1\noid sha256:abc')
            with self.assertRaisesRegex(ValueError, 'Git LFS'): download_models.copy_model(source,dest)
            (source/'model.pt').write_bytes(b'weights');(source/'vocab.txt').write_text('vocab')
            download_models.copy_model(source,dest)
            self.assertEqual((dest/'vocab.txt').read_text(),'vocab')
            self.assertEqual((dest/'model.pt').read_bytes(),b'weights')

if __name__=='__main__': unittest.main()
