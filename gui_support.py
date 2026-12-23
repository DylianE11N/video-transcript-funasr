"""Background process helpers shared by the two desktop windows."""
import os
import subprocess
import time


def terminate_tree(process):
    """Called on a background thread: stop the worker and its subprocesses."""
    if process.poll() is not None:
        return
    if os.name == 'nt':
        try:
            result = subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    if process.poll() is None:
        process.terminate()


def elapsed(seconds):
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, sec = divmod(rem, 60)
    return f'{hours:02}:{minutes:02}:{sec:02}'
