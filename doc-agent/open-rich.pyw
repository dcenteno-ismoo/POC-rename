"""Desktop entry point for the local Project RICH workspace."""
import ctypes
import http.client
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
URL = 'http://127.0.0.1:8000/search'


def ready():
    conn = http.client.HTTPConnection('127.0.0.1', 8000, timeout=4)
    try:
        conn.request('GET', '/search')
        response = conn.getresponse()
        return response.status == 200 and b'Project RICH' in response.read(2048)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def main():
    if not ready():
        log = ROOT / 'work' / 'desktop-start.log'
        log.parent.mkdir(exist_ok=True)
        with log.open('ab') as output:
            process = subprocess.Popen(
                [str(Path(sys.executable).with_name('python.exe')), '-m', 'docagent.web', '--no-browser'],
                cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        deadline = time.monotonic() + 180
        while not ready():
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(f'Could not start Project RICH. Check {log}')
            time.sleep(1)
    os.startfile(URL)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), 'Project RICH', 16)
