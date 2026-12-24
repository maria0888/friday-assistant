"""FRIDAY como aplicativo de desktop, com janela própria (sem navegador) e chamada por voz, como a Siri.

- Duplo clique no atalho "FRIDAY": abre a janela (ou traz para a frente, se já estiver aberta).
- Com --escondida (usado ao iniciar com o Windows): fica em segundo plano, só escutando.
- Ao ouvir "Friday": a janela aparece, ela cumprimenta e ouve o pedido.
- Fechar a janela (X) só esconde: ela continua escutando. Para desligar de vez, use o atalho "Desligar FRIDAY".
"""
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
os.chdir(BASE)
(BASE / "data").mkdir(exist_ok=True)
LAUNCH_LOG = BASE / "data" / "launcher.log"


def note(msg: str):
    with open(LAUNCH_LOG, "a", encoding="utf-8") as fh:
        fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def alert(msg: str):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "FRIDAY", 0x10)
    except Exception:
        pass


try:
    from app.config import settings  # noqa: E402
    from app import hostos  # noqa: E402
except Exception:
    note("erro ao carregar a FRIDAY:\n" + traceback.format_exc())
    alert(f"A FRIDAY não conseguiu carregar. Detalhes em:\n{LAUNCH_LOG}")
    raise

PORT = settings.PORT
CTRL_PORT = PORT + 1               # porta interna: "mostrar" e "desligar" vindos dos atalhos
URL = f"http://127.0.0.1:{PORT}/"
LOG = BASE / "data" / "friday.log"
PID = BASE / "data" / "friday.pid"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def up() -> bool:
    try:
        with urllib.request.urlopen(URL + "health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def start_server():
    py = BASE / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    log = open(LOG, "ab")
    p = subprocess.Popen([str(py), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
                         cwd=str(BASE), stdout=log, stderr=log, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    PID.write_text(str(p.pid))


def send_ctrl(cmd: str) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", CTRL_PORT), timeout=1.5) as s:
            s.sendall(cmd.encode())
        return True
    except OSError:
        return False


class Desktop:
    """Funções que a página da janela pode chamar (window.pywebview.api.*)."""

    # atributos com "_" não ficam visíveis para a página
    def __init__(self):
        self._win = None
        self._listener = None

    # --- chamadas vindas da página ---
    def chave(self):
        return settings.ADMIN_SECRET

    def falando(self, on):
        if self._listener:
            self._listener.speaking = bool(on)

    def ouvir(self, espera=5):
        """Grava o pedido da senhora e devolve o texto."""
        from app import stt
        if not self._listener or not self._listener.ready:
            return {"erro": (self._listener.error if self._listener else "") or "microfone indisponível"}
        wav = self._listener.record(float(espera))
        if not wav:
            return {"texto": ""}
        self._stage("transcrevendo")
        return {"texto": stt.transcrever(wav)}

    def _stage(self, etapa):
        try:
            self._win.evaluate_js(f"window.fridayStage && fridayStage('{etapa}')")
        except Exception:
            pass

    def escuta_status(self):
        if not self._listener:
            return {"ok": False, "erro": "escuta desligada"}
        return {"ok": self._listener.ready, "erro": self._listener.error}

    def esconder(self):
        self._win.hide()

    # --- "Minha voz": cadastro da voz da dona ---
    def voz_status(self):
        from app.wake import VoiceID
        v = VoiceID()
        pronto = bool(self._listener and self._listener.spk)
        return {"cadastrada": v.enrolled(), "ativa": settings.VOICE_ID and v.enrolled(), "modelo": pronto,
                "limiar": v.data.get("limiar")}

    def voz_amostra(self):
        """Grava uma frase da senhora para o cadastro da voz."""
        from app.wake import pcm_from_wav
        if not self._listener or not self._listener.ready:
            return {"ok": False, "erro": "microfone indisponível"}
        if not self._listener.spk:
            return {"ok": False, "erro": "falta o modelo de voz: rode INSTALAR_VOZ.ps1"}
        wav = self._listener.record(6)
        if not wav:
            return {"ok": False, "erro": "não ouvi nada"}
        pcm = pcm_from_wav(wav)
        if len(pcm) < 2 * 16000 * 2:
            return {"ok": False, "erro": "foi muito curto, fale a frase inteira"}
        vec = self._listener.embed(pcm)
        if not vec:
            return {"ok": False, "erro": "não consegui analisar, tente de novo"}
        self._amostras = (getattr(self, "_amostras", []) + [vec])[-5:]
        return {"ok": True, "amostras": len(self._amostras)}

    def voz_salvar(self):
        from app.wake import VoiceID
        am = getattr(self, "_amostras", [])
        if len(am) < 3:
            return {"ok": False, "erro": "preciso de 3 frases"}
        d = VoiceID().save(am)
        self._amostras = []
        note(f"voz cadastrada (limiar {d['limiar']}, semelhancas {d['semelhancas']})")
        return {"ok": True, "limiar": d["limiar"]}

    def voz_apagar(self):
        from app.wake import VoiceID
        VoiceID().clear()
        self._amostras = []
        return {"ok": True}

    # --- janela ---
    def _show(self):
        w = self._win
        try:
            w.show()
            w.restore()
            w.on_top = True
            hostos.activate_window("FRIDAY")
            time.sleep(0.4)
            w.on_top = False
        except Exception:
            note("falha ao mostrar janela:\n" + traceback.format_exc())

    def _on_wake(self):
        note("chamada por voz")
        try:
            self._win.evaluate_js("window.stopSpeech && stopSpeech()")   # se ela estava falando, para na hora
        except Exception:
            pass
        from app.wake import VoiceID
        lst = self._listener
        wake_audio = lst.last_wake_audio
        # se ela já emendou o pedido ("Friday, abre o VS Code"), começa a gravar na hora
        cap = lst.start_capture(0.9)
        vid = VoiceID()
        if settings.VOICE_ID and vid.enrolled() and lst.spk:
            time.sleep(1.2)                   # um pedacinho da fala ajuda a reconhecer a voz
            ok, sc = vid.accepts(lst.embed(wake_audio + b"".join(cap.chunks)))
            note(f"voz: semelhanca {sc:.2f} (limiar {vid.data.get('limiar')}) -> {'aceita' if ok else 'ignorada'}")
            if not ok:
                lst.abort(cap)
                return                        # não é a voz da dona (TV, outra pessoa): ignora
        self._show()
        self._stage("ouvindo")
        wav = lst.finish(cap)
        texto = ""
        if wav:
            from app import stt
            self._stage("transcrevendo")
            texto = stt.transcrever(wav)
        import json
        self._win.evaluate_js(f"window.fridayWake && fridayWake({json.dumps(texto)})")

    def _quit(self):
        note("desligando")
        try:
            if PID.exists():
                subprocess.run(["taskkill", "/PID", PID.read_text().strip(), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW)
                PID.unlink(missing_ok=True)
        except Exception:
            pass
        os._exit(0)

    def _ctrl_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", CTRL_PORT))
        srv.listen(4)
        while True:
            conn, _ = srv.accept()
            with conn:
                cmd = conn.recv(32).decode(errors="ignore").strip()
            if cmd == "mostrar":
                self._show()
            elif cmd == "desligar":
                self._quit()


def main():
    hidden = "--escondida" in sys.argv
    if send_ctrl("mostrar"):            # já está aberta: só aparece
        return
    note(f"abrindo (python={sys.executable}, porta={PORT}, escondida={hidden})")
    if not up():
        start_server()
        for _ in range(60):
            if up():
                break
            time.sleep(0.5)
        else:
            note("o servidor nao respondeu em 30 s")
            alert(f"A FRIDAY não conseguiu ligar. Veja o arquivo:\n{LOG}")
            return
    try:
        import webview
    except ImportError:
        alert("Falta instalar a janela da FRIDAY. No PowerShell, dentro da pasta FRIDAY_V5, rode:\n.\\INSTALAR_VOZ.ps1")
        return
    # a voz da FRIDAY toca sem precisar clicar antes
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")

    app = Desktop()
    app._win = webview.create_window("FRIDAY", URL + "#desktop", js_api=app, width=1440, height=900,
                                    min_size=(960, 640), background_color="#020814", hidden=hidden)

    def on_closing():
        threading.Thread(target=app._win.hide, daemon=True).start()
        return False                    # o X só esconde; ela continua escutando

    app._win.events.closing += on_closing
    threading.Thread(target=app._ctrl_server, daemon=True).start()

    from app.wake import WakeListener
    app._listener = WakeListener(app._on_wake)
    app._listener.start()

    webview.start(private_mode=False, storage_path=str(BASE / "data" / "janela"), icon=str(BASE / "friday.ico"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        note("erro:\n" + traceback.format_exc())
        alert(f"A FRIDAY deu erro ao abrir. Detalhes em:\n{LAUNCH_LOG}")
