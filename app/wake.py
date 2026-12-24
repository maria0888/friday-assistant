"""Escuta do nome "Friday", como a Siri.

- O reconhecimento do nome roda 100% no computador (Vosk, modelo pequeno em inglês, só procura a palavra "friday").
  Nenhum áudio sai do computador enquanto ela só está esperando ser chamada.
- Depois de chamada, grava o pedido até a senhora parar de falar e manda só esse trecho para transcrição.
"""
import io
import json
import math
import queue
import threading
import time
import wave
from array import array
from pathlib import Path

RATE = 16000
BLOCK = 1600                      # 0,1 s por bloco
ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "modelos" / "vosk-en"
SPK_DIR = ROOT / "modelos" / "vosk-spk"
VOICE_FILE = ROOT / "data" / "voz_id.json"
WAKE_WORDS = {"friday"}


def rms(block: bytes) -> float:
    a = array("h", block)
    if not a:
        return 0.0
    return math.sqrt(sum(x * x for x in a) / len(a))


def to_wav(chunks: list[bytes]) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(chunks))
    return buf.getvalue()


def pcm_from_wav(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav)) as w:
        return w.readframes(w.getnframes())


def cosine(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return num / den if den else 0.0


class VoiceID:
    """Impressão da voz da dona, guardada só no computador (data/voz_id.json)."""

    def __init__(self, path: Path = VOICE_FILE):
        self.path = path
        self.data = {}
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass

    def enrolled(self) -> bool:
        return len(self.data.get("vetores", [])) >= 2

    def save(self, vectors: list[list[float]]):
        sims = [cosine(a, b) for i, a in enumerate(vectors) for b in vectors[i + 1:]]
        # limiar calibrado pelas próprias amostras dela: um pouco abaixo da menor semelhança entre elas
        limiar = max(0.25, min(0.75, (min(sims) if sims else 0.6) - 0.15))
        self.data = {"vetores": vectors, "limiar": round(limiar, 3), "semelhancas": [round(x, 3) for x in sims]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return self.data

    def clear(self):
        self.data = {}
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def score(self, vec: list[float]) -> float:
        return max((cosine(vec, v) for v in self.data.get("vetores", [])), default=0.0)

    def accepts(self, vec: list[float] | None) -> tuple[bool, float]:
        if not self.enrolled():
            return True, 1.0
        if not vec:
            return False, 0.0
        sc = self.score(vec)
        return sc >= float(self.data.get("limiar", 0.5)), sc


class Capture:
    """Junta blocos de áudio até a pessoa parar de falar."""

    def __init__(self, noise: float, wait_s: float, silence_s: float = 1.6, max_s: float = 25.0):
        self.threshold = max(450.0, noise * 3.0)
        self.wait_blocks = int(wait_s * RATE / BLOCK)
        self.silence_blocks = int(silence_s * RATE / BLOCK)
        self.max_blocks = int(max_s * RATE / BLOCK)
        self.chunks: list[bytes] = []
        self.spoke = False
        self.quiet = 0
        self.done = threading.Event()

    def feed(self, block: bytes):
        if self.done.is_set():
            return
        self.chunks.append(block)
        loud = rms(block) > self.threshold
        if loud:
            self.spoke, self.quiet = True, 0
        else:
            self.quiet += 1
        n = len(self.chunks)
        if (not self.spoke and n >= self.wait_blocks) or (self.spoke and self.quiet >= self.silence_blocks) or n >= self.max_blocks:
            self.done.set()

    def result(self) -> bytes | None:
        return to_wav(self.chunks) if self.spoke else None


class WakeListener:
    def __init__(self, on_wake):
        self.on_wake = on_wake
        self.speaking = False           # FRIDAY falando: não escuta (para não se chamar sozinha)
        self.capture: Capture | None = None
        self.noise = 300.0
        self.last_wake = 0.0
        self.error = ""
        self.ready = False
        self.model = None
        self.spk = None
        self.ring: list[bytes] = []        # últimos 2,5 s antes do nome (para reconhecer a voz)
        self.last_wake_audio = b""

    def available(self) -> bool:
        return MODEL_DIR.exists()

    def start(self):
        threading.Thread(target=self._run, name="friday-escuta", daemon=True).start()

    def record(self, wait_s: float = 5.0) -> bytes | None:
        """Grava um pedido: espera a pessoa começar a falar (até wait_s) e para quando ela fica em silêncio."""
        if not self.ready:
            return None
        return self.finish(self.start_capture(wait_s))

    def start_capture(self, wait_s: float) -> "Capture":
        cap = Capture(self.noise, wait_s)
        self.capture = cap
        return cap

    def finish(self, cap: "Capture") -> bytes | None:
        cap.done.wait(cap.wait_blocks * BLOCK / RATE + 27)
        if self.capture is cap:
            self.capture = None
        return cap.result()

    def abort(self, cap: "Capture"):
        cap.done.set()
        if self.capture is cap:
            self.capture = None

    def embed(self, pcm: bytes) -> list[float] | None:
        """Impressão da voz de um trecho de áudio (precisa do modelo de voz instalado)."""
        if not self.model or not self.spk or len(pcm) < RATE:     # menos de 0,5 s não dá
            return None
        import vosk
        rec = vosk.KaldiRecognizer(self.model, RATE)
        rec.SetSpkModel(self.spk)
        rec.AcceptWaveform(pcm)
        return json.loads(rec.FinalResult()).get("spk")

    def _run(self):
        try:
            import sounddevice as sd
            import vosk
        except Exception as e:
            self.error = f"faltam bibliotecas de voz ({e}). Rode INSTALAR_VOZ.ps1"
            return
        if not self.available():
            self.error = "modelo de voz não encontrado. Rode INSTALAR_VOZ.ps1"
            return
        vosk.SetLogLevel(-1)
        self.model = vosk.Model(str(MODEL_DIR))
        if SPK_DIR.exists():
            try:
                self.spk = vosk.SpkModel(str(SPK_DIR))
            except Exception:
                self.spk = None
        rec = vosk.KaldiRecognizer(self.model, RATE, json.dumps(["friday", "hey friday", "[unk]"]))
        rec.SetWords(True)
        q: queue.Queue = queue.Queue()
        while True:
            try:
                with sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                                       callback=lambda data, *_: q.put(bytes(data))):
                    self.ready, self.error = True, ""
                    while True:
                        block = q.get()
                        cap = self.capture
                        if cap is not None:
                            cap.feed(block)
                            continue
                        self.ring = (self.ring + [block])[-25:]
                        if not self.speaking:
                            level = rms(block)
                            self.noise = self.noise * 0.97 + min(level, 3000) * 0.03
                        heard = False
                        if rec.AcceptWaveform(block):
                            res = json.loads(rec.Result())
                            # enquanto ela fala, só aceita o nome com muita certeza (para não se chamar sozinha)
                            min_conf = 0.92 if self.speaking else 0.6
                            heard = any(w.get("word") in WAKE_WORDS and w.get("conf", 0) >= min_conf for w in res.get("result", []))
                        elif not self.speaking:
                            heard = bool(WAKE_WORDS & set(json.loads(rec.PartialResult()).get("partial", "").split()))
                        if heard:
                            rec.Reset()
                            if time.time() - self.last_wake > 2.5:
                                self.last_wake = time.time()
                                self.last_wake_audio = b"".join(self.ring)
                                threading.Thread(target=self.on_wake, daemon=True).start()
            except Exception as e:                 # microfone desconectado etc.: tenta de novo
                self.ready, self.error = False, f"microfone indisponível: {str(e)[:120]}"
                time.sleep(5)
