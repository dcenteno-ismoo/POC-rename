"""Exercise the staged desktop service without opening a browser."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.request import urlopen

import desktop
import launch


with tempfile.TemporaryDirectory(prefix="RICH test ") as folder:
    for key in list(os.environ):
        if key.startswith("DOCAGENT_"):
            del os.environ[key]
    os.environ["DOCAGENT_ROOT"] = folder
    root = Path(folder)
    visits = []
    run = desktop.run

    def check(url):
        try:
            with urlopen(url, timeout=10) as response:
                assert b"Project RICH" in response.read()
            visits.append(url)
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            subprocess.run([pythonw, launch.__file__, "--stop" if len(visits) == 2 else "--desktop"],
                           check=True, timeout=10)
        except Exception:
            (root / ".desktop-stop").touch()
            raise

    def visit(url):
        threading.Thread(target=check, args=(url,), daemon=True).start()

    desktop.run = lambda data: run(data, show=visit)
    sys.argv = [launch.__file__, "--desktop"]
    timer = threading.Timer(35, lambda: (root / ".desktop-stop").touch())
    timer.start()
    try:
        launch.main()
    finally:
        timer.cancel()
        log = sys.stdout
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
        if log is not sys.stdout:
            log.close()
        print((root / "desktop.log").read_text(encoding="utf-8")[-1500:])
    assert len(visits) == 2 and visits[0] == visits[1] and not (root / ".desktop-stop").exists(), visits
    assert (root / "settings.json").is_file()
    print("Passed desktop launch, reopen and shutdown", visits[0])
