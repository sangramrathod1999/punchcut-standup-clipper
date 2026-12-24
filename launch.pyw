"""Single local service, multiple launches. No command window or sign-in."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:"+os.environ.get("PUNCHCUT_PORT","8765")


def ready():
    try:
        with urlopen(URL+"/health",timeout=.6) as resp:
            return resp.read(16)==b"Punchcut"
    except OSError:
        return False


def launch():
    if not ready():
        data = Path(os.environ["LOCALAPPDATA"])/"Punchcut"
        data.mkdir(exist_ok=True)
        with (data/"startup.log").open("a") as log:
            subprocess.Popen([sys.executable,str(ROOT/"app.py")],cwd=ROOT,
                             stdout=log,stderr=log,stdin=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(120):
            if ready():
                break
            time.sleep(.4)
        else:
            raise RuntimeError(f"Could not start the local server. Check {data / 'startup.log'}")
    edge = Path(os.environ["ProgramFiles(x86)"])/"Microsoft/Edge/Application/msedge.exe"
    if edge.exists():
        subprocess.Popen([str(edge),"--app="+URL,"--window-size=1320,900"])
    else:
        webbrowser.open(URL)


if __name__=="__main__":
    try:
        launch()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(0,str(exc),"Punchcut",16)
