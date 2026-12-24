"""Cliente da WhatsApp Cloud API (Meta) — sem intermediários pagos.

Só é chamado depois de uma autorização sua. Em DRY_RUN=true nada sai de verdade.
"""
import mimetypes
from pathlib import Path

import httpx

from ..config import settings, MEDIA_IN_DIR

WINDOW_SECONDS = 24 * 3600


class SendError(Exception):
    pass


def _base() -> str:
    return f"https://graph.facebook.com/{settings.WA_GRAPH_VERSION}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.WA_ACCESS_TOKEN}"}


def configured() -> bool:
    return bool(settings.WA_PHONE_NUMBER_ID and settings.WA_ACCESS_TOKEN)


def window_open(last_in_at: int | None, now: int) -> bool:
    """A Meta só aceita mensagem livre até 24h depois da última mensagem do cliente."""
    return bool(last_in_at) and now - int(last_in_at) < WINDOW_SECONDS


def _post_message(body: dict) -> str:
    if settings.DRY_RUN:
        return "dryrun." + str(abs(hash(str(body))))[:12]
    if not configured():
        raise SendError("WhatsApp não configurado no .env (WA_PHONE_NUMBER_ID / WA_ACCESS_TOKEN)")
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", **body}
    r = httpx.post(f"{_base()}/{settings.WA_PHONE_NUMBER_ID}/messages", headers=_headers(), json=body, timeout=30)
    if r.status_code >= 300:
        raise SendError(f"Meta recusou ({r.status_code}): {r.text[:300]}")
    return r.json()["messages"][0]["id"]


def upload_media(path: Path) -> str:
    if settings.DRY_RUN:
        return "dryrun-media"
    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    if path.suffix.lower() == ".ogg":
        mime = "audio/ogg"
    with path.open("rb") as fh:
        r = httpx.post(
            f"{_base()}/{settings.WA_PHONE_NUMBER_ID}/media",
            headers=_headers(),
            data={"messaging_product": "whatsapp", "type": mime},
            files={"file": (path.name, fh, mime)},
            timeout=120,
        )
    if r.status_code >= 300:
        raise SendError(f"Falha ao subir mídia ({r.status_code}): {r.text[:300]}")
    return r.json()["id"]


def send_text(to: str, text: str) -> str:
    return _post_message({"to": to, "type": "text", "text": {"body": text, "preview_url": False}})


def send_audio(to: str, path: Path) -> str:
    if not path.exists():
        raise SendError(f"Áudio não encontrado: {path.name}")
    return _post_message({"to": to, "type": "audio", "audio": {"id": upload_media(path)}})


def send_document(to: str, path: Path, caption: str = "") -> str:
    if not path.exists():
        raise SendError(f"Documento não encontrado: {path.name}")
    doc = {"id": upload_media(path), "filename": path.name}
    if caption:
        doc["caption"] = caption
    return _post_message({"to": to, "type": "document", "document": doc})


def download_media(media_id: str, wa_id: str) -> str | None:
    """Baixa fotos/documentos/áudios que o cliente mandou. Baixar é gratuito."""
    if settings.DRY_RUN or not configured() or not media_id:
        return None
    meta = httpx.get(f"{_base()}/{media_id}", headers=_headers(), timeout=30)
    if meta.status_code >= 300:
        return None
    info = meta.json()
    ext = mimetypes.guess_extension((info.get("mime_type") or "").split(";")[0]) or ".bin"
    folder = MEDIA_IN_DIR / wa_id
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{media_id}{ext}"
    data = httpx.get(info["url"], headers=_headers(), timeout=120, follow_redirects=True)
    if data.status_code >= 300:
        return None
    dest.write_bytes(data.content)
    return str(dest)
