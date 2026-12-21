"""Windows desktop entry point. Keep scans running between window visits."""

import errno
import msvcrt
import os
from pathlib import Path
import socket
import subprocess
import webbrowser


def open_window(url):
    for browser in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if not os.environ.get(key):
                continue
            exe = Path(os.environ[key]) / browser
            if exe.is_file():
                try:
                    subprocess.Popen([str(exe), "--app=" + url, "--start-maximized", "--no-first-run"])
                    return
                except OSError:
                    continue
    if not webbrowser.open(url):
        raise RuntimeError(f"Open {url} in a web browser.")


def run(folder, stop=False, show=open_window):
    # The lock is released by Windows even after a crash. A second shortcut
    # click asks the existing process to open its own URL.
    reopen = folder / ".desktop-open"
    quit_request = folder / ".desktop-stop"
    with (folder / ".desktop-lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno != errno.EACCES:
                raise
            (quit_request if stop else reopen).touch()
            return
        if stop:
            return
        quit_request.unlink(missing_ok=True)
        reopen.unlink(missing_ok=True)

        import uvicorn
        from docagent.web import app

        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                listener.bind(("127.0.0.1", 8000))
            except OSError:
                listener.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{listener.getsockname()[1]}/search"

            class DesktopServer(uvicorn.Server):
                async def on_tick(self, counter):
                    if await super().on_tick(counter):
                        return True
                    if counter % 5 == 0:
                        if quit_request.exists():
                            quit_request.unlink(missing_ok=True)
                            return True
                        if counter == 0 or reopen.exists():
                            reopen.unlink(missing_ok=True)
                            show(url)
                    return False

            server = DesktopServer(uvicorn.Config(app, log_config=None, log_level="warning"))
            server.run(sockets=[listener])
            if not server.started:
                raise RuntimeError("The local server failed to start. Check desktop.log.")
