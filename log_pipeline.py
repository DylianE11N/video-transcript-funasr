"""Parse merged child output, preserve raw diagnostics, and separate progress."""
import codecs
from collections import deque
import json
import re
import threading

PREFIX = '@@TRANSCRIPT_PROGRESS@@'
ANSI = re.compile(r'\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-_]')
LEVEL = re.compile(r'\b(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\b', re.I)
PERF = re.compile(r'(?:\brtf(?:_avg)?\s*:|["\'](?:load_data|extract_feat|forward|batch_size)["\']\s*:|\d{1,3}%\|)', re.I)

class OutputParser:
    def __init__(self, progress, log):
        self.progress = progress
        self.log = log
        self.buf = ''
        self.after_cr = False
        self.traceback = False
        self.tail = deque(maxlen=30)

    def emit(self, raw, carriage=False):
        line = ANSI.sub('', raw).replace('\x00', '').strip()
        if not line:
            return
        if line.startswith(PREFIX):
            try:
                event = json.loads(line[len(PREFIX):])
                if isinstance(event, dict):
                    self.progress(event)
                    return
            except (ValueError, TypeError):
                pass
            self.log('WARNING', '无法解析进度事件，原始信息已保存在完整日志。')
            return
        match = LEVEL.search(line)
        word = match.group(1).upper() if match else ''
        if 'Traceback (most recent call last)' in line:
            self.traceback = True
        if self.traceback or word in ('ERROR', 'CRITICAL') or re.search(r'\b\w*(?:Error|Exception|Failure)\b|错误|失败', line, re.I):
            severity = 'ERROR'
        elif word in ('WARNING', 'WARN') or '警告' in line:
            severity = 'WARNING'
        elif PERF.search(line) or word == 'DEBUG' or line.startswith(('Building prefix dict ', 'Loading model from cache ', 'Dumping model to file cache ', 'Loading model cost ', 'Prefix dict has been built ')) or (carriage and re.search(r'\d{1,3}%|\d+\s*/\s*\d+.*(?:it/s|s/it)', line)) or (word == 'INFO' and re.match(r'^\d{4}-\d\d-', line)):
            severity = 'DEBUG'
        else:
            severity = 'INFO'
        if severity != 'DEBUG':
            self.tail.append(line)
            self.log(severity, line)
        if self.traceback and re.match(r'^[\w.]+(?:Error|Exception|Warning|Exit|Interrupt)(?::|$)', line):
            self.traceback = False

    def feed(self, text):
        for ch in text:
            if self.after_cr:
                self.emit(self.buf, carriage=(ch != '\n'))
                self.buf = ''
                self.after_cr = False
                if ch == '\n':
                    continue
            if ch == '\r':
                self.after_cr = True
            elif ch == '\n':
                self.emit(self.buf)
                self.buf = ''
            else:
                self.buf += ch
                # Bound unterminated records; complete original bytes remain in the log file.
                if len(self.buf) >= 65536:
                    self.emit(self.buf)
                    self.buf = ''

    def finish(self):
        self.emit(self.buf, carriage=self.after_cr)
        self.buf = ''


def consume_output(process, on_progress, on_log, log_path=None):
    """Read stdout with stderr merged by Popen; write unmodified bytes to disk."""
    parser = OutputParser(on_progress, on_log)
    decoder = codecs.getincrementaldecoder('utf-8')('replace')
    raw_file = None
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            raw_file = log_path.open('wb')
        except OSError as exc:
            on_log('ERROR', f'无法保存完整日志：{exc}')
    try:
        while True:
            chunk = process.stdout.read1(8192)
            if not chunk:
                break
            if raw_file:
                try:
                    raw_file.write(chunk)
                except OSError as exc:
                    raw_file.close()
                    raw_file = None
                    on_log('ERROR', f'写入完整日志失败：{exc}')
            parser.feed(decoder.decode(chunk))
        parser.feed(decoder.decode(b'', final=True))
        parser.finish()
        return process.wait(), list(parser.tail)
    finally:
        if raw_file:
            raw_file.close()
        process.stdout.close()


class LatestProgress:
    """Single latest value per job, bounded by the number of active jobs."""
    def __init__(self):
        self.lock = threading.Lock()
        self.values = {}

    def put(self, key, event):
        with self.lock:
            self.values[key] = event

    def pop_all(self):
        with self.lock:
            values, self.values = self.values, {}
        return values

    def pop(self, key):
        with self.lock:
            return self.values.pop(key, None)
