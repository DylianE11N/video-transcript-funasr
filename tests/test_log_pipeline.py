import io
import json
import sys
import subprocess
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from log_pipeline import OutputParser, LatestProgress, consume_output

class LogTests(unittest.TestCase):
    def test_control_sequences_and_errors(self):
        logs, events = [], []
        parser = OutputParser(events.append, lambda level, text: logs.append((level, text)))
        for part in ['\x1b[32', 'm 10%|foo| 1/10 [00:01<00:09, 1it/s]\x1b[0m\r',
                     '20%|bar| 2/10 [00:02<00:08, 1it/s]\r',
                     '关键警告 WARNING: 内容不能丢\r', '\n',
                     "{'load_data': 0.01, 'forward': 0.02}\n",
                     '@@TRANSCRIPT_PROGRESS@@{"status":"识别片段","percent":35}\n',
                     'Traceback (most recent call last):\n',
                     '  File "a.py", line 1, in f\n    raise RuntimeError("测试")\n',
                     'RuntimeError: 测试\n', '普通有用信息\n']:
            parser.feed(part)
        parser.finish()
        joined = '\n'.join(line for _, line in logs)
        self.assertNotIn('10%|', joined)
        self.assertNotIn('load_data', joined)
        self.assertIn('关键警告', joined)
        self.assertIn('Traceback', joined)
        self.assertIn('raise RuntimeError', joined)
        self.assertIn('RuntimeError: 测试', joined)
        self.assertEqual(events[0]['percent'], 35)
        self.assertTrue(any(level == 'WARNING' for level, _ in logs))
        self.assertTrue(any(level == 'ERROR' for level, _ in logs))
    def test_latest_is_bounded(self):
        box = LatestProgress()
        for i in range(100000): box.put('one', {'percent': i})
        self.assertEqual(len(box.values), 1)
        self.assertEqual(box.pop('one')['percent'], 99999)
    def test_real_pipe_retains_raw_and_events(self):
        cmd = 'import sys; print("@@TRANSCRIPT_PROGRESS@@{\\"phase\\":\\"transcribe\\",\\"percent\\":12}",flush=True); sys.stderr.write("warning: test\\n");sys.stderr.flush(); print("done")'
        p = subprocess.Popen([sys.executable, '-u', '-c', cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        logs, events = [], []
        path = Path(__file__).parent / '日志测试原始输出.log'
        try:
            code, _ = consume_output(p, events.append, lambda a,b: logs.append((a,b)), path)
            self.assertEqual(code, 0)
            self.assertEqual(events[0]['percent'], 12)
            self.assertIn('warning: test', path.read_text(encoding='utf-8'))
            self.assertTrue(any(a=='WARNING' for a,b in logs))
        finally:
            path.unlink(missing_ok=True)

if __name__ == '__main__': unittest.main()
