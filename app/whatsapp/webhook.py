"""Tradução dos webhooks da Meta (Cloud API + Coexistence) para eventos simples.

Campos tratados:
  messages            -> mensagem do cliente (e status dos envios feitos pela API)
  smb_message_echoes  -> mensagem que a EQUIPE enviou pelo app WhatsApp Business
  history             -> histórico antigo sincronizado do app (uma vez, no onboarding)
  smb_app_state_sync  -> contatos salvos no app (nomes)
"""
import hashlib
import hmac

from ..config import settings

MEDIA_TYPES = {"image", "audio", "video", "document", "sticker", "voice"}


def valid_signature(raw_body: bytes, header: str | None) -> bool:
    """Confere a assinatura X-Hub-Signature-256 para garantir que veio da Meta."""
    if not settings.WA_APP_SECRET:
        return True  # sem segredo configurado (modo de teste local)
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.WA_APP_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def digits(n) -> str:
    return "".join(ch for ch in str(n or "") if ch.isdigit())


def message_text(m: dict) -> str:
    t = m.get("type")
    body = m.get(t) if isinstance(m.get(t), dict) else {}
    if t == "text":
        return body.get("body", "")
    if t in ("image", "video", "document"):
        parts = [body.get("caption") or "", f"[{t}: {body.get('filename', '')}]".replace(": ]", "]")]
        return " ".join(p for p in parts if p).strip()
    if t in ("audio", "voice"):
        return "[áudio]"
    if t == "sticker":
        return "[figurinha]"
    if t == "location":
        return f"[localização: {body.get('name') or ''} {body.get('address') or ''}]".strip()
    if t == "reaction":
        return f"[reagiu {body.get('emoji', '')}]"
    if t == "interactive":
        i = body.get("button_reply") or body.get("list_reply") or {}
        return i.get("title", "[interativo]")
    if t == "button":
        return (m.get("button") or {}).get("text", "[botão]")
    if t == "contacts":
        return "[contato compartilhado]"
    if t == "edit":
        inner = (body or {}).get("message") or {}
        return "[editada] " + message_text(inner) if inner else "[editada]"
    if t == "revoke":
        return "[apagou uma mensagem]"
    return f"[{t}]"


def _media_id(m: dict) -> str | None:
    t = m.get("type")
    body = m.get(t) if isinstance(m.get(t), dict) else {}
    return body.get("id") if t in MEDIA_TYPES else None


def parse(payload: dict) -> list[dict]:
    """Devolve uma lista de eventos normalizados."""
    events: list[dict] = []
    business = digits(settings.WA_BUSINESS_NUMBER)
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            field = change.get("field")
            v = change.get("value", {}) or {}
            pid = str((v.get("metadata") or {}).get("phone_number_id") or "")
            biz = digits((v.get("metadata") or {}).get("display_phone_number")) or business
            n_before = len(events)

            if field == "messages":
                names = {digits(c.get("wa_id")): (c.get("profile") or {}).get("name") for c in v.get("contacts", []) or []}
                for m in v.get("messages", []) or []:
                    wa = digits(m.get("from"))
                    events.append({
                        "kind": "message", "direction": "in", "origin": "cliente",
                        "id": m.get("id"), "wa_id": wa, "name": names.get(wa),
                        "type": m.get("type"), "text": message_text(m),
                        "media_id": _media_id(m), "ts": int(m.get("timestamp") or 0),
                    })
                for s in v.get("statuses", []) or []:
                    pricing = s.get("pricing") or {}
                    events.append({
                        "kind": "status", "id": s.get("id"), "wa_id": digits(s.get("recipient_id")),
                        "status": s.get("status"), "billable": pricing.get("billable"),
                        "pricing_type": pricing.get("type"), "ts": int(s.get("timestamp") or 0),
                        "errors": s.get("errors"),
                    })

            elif field == "smb_message_echoes":
                for m in v.get("message_echoes", []) or []:
                    events.append({
                        "kind": "message", "direction": "out", "origin": "equipe_app",
                        "id": m.get("id"), "wa_id": digits(m.get("to")), "name": None,
                        "type": m.get("type"), "text": message_text(m),
                        "media_id": _media_id(m), "ts": int(m.get("timestamp") or 0),
                    })

            elif field == "history":
                for chunk in v.get("history", []) or []:
                    if chunk.get("errors"):
                        events.append({"kind": "history_error", "errors": chunk.get("errors")})
                    for thread in chunk.get("threads", []) or []:
                        thread_wa = digits(thread.get("id"))
                        for m in thread.get("messages", []) or []:
                            frm = digits(m.get("from"))
                            out = bool(biz) and frm == biz or (m.get("history_context") or {}).get("from_me") is True
                            events.append({
                                "kind": "message", "direction": "out" if out else "in", "origin": "historico",
                                "id": m.get("id"), "wa_id": thread_wa or (digits(m.get("to")) if out else frm),
                                "name": None, "type": m.get("type"), "text": message_text(m),
                                "media_id": None, "ts": int(m.get("timestamp") or 0),
                            })

            elif field == "account_update":
                pn = v.get("phone_number")
                pn_id = pn.get("id") if isinstance(pn, dict) else v.get("phone_number_id")
                events.append({"kind": "account_update", "waba_id": str(entry.get("id") or ""),
                               "phone_number_id": str(pn_id or ""), "event": str(v.get("event") or "ACCOUNT_UPDATE"),
                               "detail": str(v)[:1000]})

            elif field == "smb_app_state_sync":
                for item in v.get("state_sync", []) or []:
                    c = item.get("contact") or {}
                    wa = digits(c.get("phone_number"))
                    if wa:
                        events.append({
                            "kind": "contact", "wa_id": wa,
                            "name": c.get("full_name") or c.get("first_name"),
                            "action": item.get("action"),
                        })
            for ev in events[n_before:]:
                ev.setdefault("phone_number_id", pid)
                ev.setdefault("waba_id", str(entry.get("id") or ""))
    return events
