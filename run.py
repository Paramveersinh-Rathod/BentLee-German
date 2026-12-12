"""Start the tutor: runs the server, opens the browser, restarts after updates."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from app.config import RESTART_CODE  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("GT_PORT", "8765"))
URL = f"http://{HOST}:{PORT}"


def open_browser_later() -> None:
    time.sleep(2)
    if os.environ.get("GT_NO_BROWSER") != "1":
        webbrowser.open(URL)


def main() -> int:
    print(f"German Voice Tutor running at {URL}  (press Ctrl+C to stop)")
    threading.Thread(target=open_browser_later, daemon=True).start()
    while True:
        cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(PORT),
               "--log-level", "warning"]
        try:
            code = subprocess.call(cmd, cwd=HERE)
        except KeyboardInterrupt:
            return 0
        if code == RESTART_CODE:
            print("Updated. Restarting...")
            continue
        return code


if __name__ == "__main__":
    sys.exit(main())
