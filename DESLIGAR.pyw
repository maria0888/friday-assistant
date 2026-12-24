"""Desliga a FRIDAY de vez: fecha a janela, para a escuta e o servidor (atalho "Desligar FRIDAY")."""
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
PID = BASE / "data" / "friday.pid"
sys.path.insert(0, str(BASE))


def main():
    try:
        from app.config import settings
        port = settings.PORT
    except Exception:
        port = 8000
    try:
        with socket.create_connection(("127.0.0.1", port + 1), timeout=1.5) as s:
            s.sendall(b"desligar")
        time.sleep(1.5)
    except OSError:
        pass
    if not PID.exists():
        return
    try:
        pid = int(PID.read_text().strip())
    except ValueError:
        PID.unlink(missing_ok=True)
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    PID.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
