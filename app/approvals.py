"""Fila de autorização: a FRIDAY só envia algo depois de um "sim" seu.

Dois caminhos:
  via="app" -> você envia pelo app WhatsApp Business (grátis). A FRIDAY só entrega o texto/link.
  via="api" -> a FRIDAY envia pela Cloud API. Gasta cota; só funciona com a janela de 24h aberta.
"""
from . import db, notify, quota
from .whatsapp import client as wa


class Refused(Exception):
    pass


def _text_of(s: dict) -> str:
    return "\n\n".join(st.get("text", "") for st in s["payload"].get("steps", []) if st.get("type") == "text")


def approve(sid: int, via: str = "app", edited_text: str | None = None, who: str = "painel") -> dict:
    s = db.get_suggestion(sid)
    if not s:
        raise Refused("Sugestão não encontrada.")
    if s["status"] != "pendente":
        raise Refused(f"Esta sugestão já está '{s['status']}'.")

    if edited_text is not None and edited_text.strip():
        s["payload"]["steps"] = [{"type": "text", "text": edited_text.strip()}]
        db.set_suggestion(sid, payload=__import__("json").dumps(s["payload"], ensure_ascii=False))
    text = _text_of(s)
    _learn(s, text, edited=edited_text is not None)

    if via == "app":
        db.set_suggestion(sid, status="copiada", decided_at=db.now(), decided_by=who,
                          result="enviar pelo app (grátis)")
        db.audit("sugestao_app", {"id": sid, "wa_id": s["wa_id"]})
        return {"ok": True, "via": "app", "texto": text, "link": notify.wa_link(s["wa_id"], text)}

    if via != "api":
        raise Refused("Canal inválido.")
    contact = db.get_contact(s["wa_id"]) or {}
    now = db.now()
    if not wa.window_open(contact.get("last_in_at"), now):
        raise Refused("A janela de 24h da Meta está fechada para este cliente. Envie pelo app (grátis).")
    steps = s["payload"].get("steps", [])
    cost = len(steps)
    if not quota.can_spend(cost):
        raise Refused(f"Cota do mês esgotada pela trava de segurança ({quota.status()['usadas']} usadas). Envie pelo app.")

    db.set_suggestion(sid, status="autorizada", decided_at=now, decided_by=who)
    sent = []
    try:
        for st in steps:
            if st.get("type") != "text":
                raise Refused("Tipo de passo não suportado nesta versão.")
            mid = wa.send_text(s["wa_id"], st["text"])
            quota.spend(1)
            db.save_message(id=mid, wa_id=s["wa_id"], direction="out", origin="friday_api", type="text",
                            text=st["text"], ts=db.now(), status="enviada")
            sent.append(mid)
    except Exception as e:
        db.set_suggestion(sid, status="falhou", result=str(e)[:500])
        db.audit("envio_falhou", {"id": sid, "erro": str(e)[:300]})
        raise Refused(f"Falha no envio: {e}") from e
    db.set_suggestion(sid, status="enviada", result=",".join(sent))
    db.update_contact(s["wa_id"], last_out_at=db.now(), attention=0, attention_reason=None)
    db.audit("sugestao_api", {"id": sid, "wa_id": s["wa_id"], "mensagens": len(sent)})
    return {"ok": True, "via": "api", "ids": sent, "cota": quota.status()}


def _learn(s: dict, text: str, edited: bool):
    """Cada resposta aprovada vira exemplo: a FRIDAY aprende o seu jeito de vender."""
    try:
        from . import knowledge
        last_in = next((m["text"] for m in reversed(db.history(s["wa_id"], 10)) if m["direction"] == "in"), "")
        if last_in and text:
            knowledge.add("Resposta aprovada", f"Cliente: {last_in}\nResposta ideal: {text}",
                          category="resposta_aprovada" if edited else "resposta_aceita", source=f"sugestao:{s['id']}")
    except Exception:
        pass


def reject(sid: int, who: str = "painel") -> dict:
    s = db.get_suggestion(sid)
    if not s or s["status"] != "pendente":
        raise Refused("Nada a descartar.")
    db.set_suggestion(sid, status="recusada", decided_at=db.now(), decided_by=who)
    return {"ok": True}
