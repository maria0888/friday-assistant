"""Voz da FRIDAY: vozes neurais da Microsoft (as mesmas do Edge), gratuitas, via edge-tts.

Precisa de internet. As frases já faladas ficam em cache (data/voz/), então repetir é instantâneo.
Se não houver internet, o painel volta para a voz do navegador.
Vozes boas em pt-BR: pt-BR-FranciscaNeural (padrão), pt-BR-ThalitaMultilingualNeural, pt-BR-AntonioNeural.
"""
import hashlib
from pathlib import Path

from .config import BASE_DIR, settings

CACHE = BASE_DIR / "data" / "voz"


def _clean(text: str) -> str:
    return " ".join(str(text or "").replace("*", "").replace("#", "").replace("`", "").split())[:1500]


async def synth(text: str) -> Path:
    import edge_tts
    text = _clean(text)
    if not text:
        raise ValueError("texto vazio")
    key = hashlib.sha256(f"{settings.VOICE_NAME}|{settings.VOICE_RATE}|{settings.VOICE_PITCH}|{text}".encode()).hexdigest()[:32]
    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / f"{key}.mp3"
    if out.exists() and out.stat().st_size > 0:
        return out
    tmp = out.with_suffix(".tmp")
    await edge_tts.Communicate(text, settings.VOICE_NAME, rate=settings.VOICE_RATE, pitch=settings.VOICE_PITCH).save(str(tmp))
    tmp.replace(out)
    # cache simples: mantém as 400 frases mais recentes
    files = sorted(CACHE.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
    for old in files[:-400]:
        try:
            old.unlink()
        except OSError:
            pass
    return out
