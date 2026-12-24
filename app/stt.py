"""Transcrição da voz da senhora (Whisper do Groq, gratuito). Só é usada depois que ela chama "Friday"."""
import httpx

from app.config import settings


def transcrever(wav: bytes) -> str:
    if not settings.GROQ_API_KEY or not wav:
        return ""
    try:
        r = httpx.post(f"{settings.GROQ_BASE_URL}/audio/transcriptions",
                       headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                       data={"model": settings.GROQ_TRANSCRIBE_MODEL, "language": "pt", "temperature": "0",
                             "prompt": "Pedido falado para a assistente FRIDAY."},
                       files={"file": ("fala.wav", wav, "audio/wav")}, timeout=30)
        r.raise_for_status()
        return (r.json().get("text") or "").strip()
    except Exception:
        return ""
