"""Monitor comercial: grava tudo o que acontece no número e mantém o funil atualizado.

Regra de ouro: este módulo NUNCA envia mensagem para cliente. Ele só registra, analisa,
cria sugestões e avisa você.
"""
import threading
import time

from . import brain, db, notify, quota
from .config import settings
from .whatsapp import client as wa
from .whatsapp.webhook import parse

CLOSED = ("assinado", "perdido")


# ---------- eventos que chegam da Meta ----------

def handle_payload(payload: dict) -> dict:
    from . import subscriptions
    counts = {"mensagens": 0, "ecos_app": 0, "historico": 0, "status": 0, "contatos": 0, "repetidos": 0, "assinantes": 0}
    own = settings.WA_PHONE_NUMBER_ID
    for ev in parse(payload):
        kind = ev["kind"]
        if kind == "account_update":
            subscriptions.account_event(ev.get("waba_id"), ev.get("phone_number_id"), ev["event"], ev["detail"])
            continue
        pid = ev.get("phone_number_id") or ""
        is_client_number = bool(pid) and ((own and pid != own) or (not own and pid in subscriptions.known_phone_ids()))
        # Número de um cliente assinante: só conta atividade (não lemos nem guardamos as conversas dele).
        if is_client_number:
            subscriptions.touch(pid, ev.get("ts"))
            counts["assinantes"] += 1
            continue
        # Comercial desligado: o seu número NÃO é lido nem gravado.
        if not settings.COMMERCIAL_MONITOR:
            counts["ignorados"] = counts.get("ignorados", 0) + 1
            continue
        if kind == "message":
            if handle_message(ev):
                key = {"cliente": "mensagens", "equipe_app": "ecos_app", "historico": "historico"}.get(ev["origin"], "mensagens")
                counts[key] += 1
            else:
                counts["repetidos"] += 1
        elif kind == "status":
            handle_status(ev)
            counts["status"] += 1
        elif kind == "contact":
            if ev["action"] != "remove":
                db.upsert_contact(ev["wa_id"], ev.get("name"))
            counts["contatos"] += 1
        elif kind == "history_error":
            db.audit("historico_erro", ev)
    return counts


def handle_message(ev: dict) -> bool:
    if not ev.get("id") or not ev.get("wa_id"):
        return False
    contact = db.get_contact(ev["wa_id"])
    is_new = contact is None
    db.upsert_contact(ev["wa_id"], ev.get("name"))
    ts = ev.get("ts") or db.now()
    text = ev.get("text") or ""
    media_path = None

    if ev["direction"] == "in" and ev.get("media_id") and ev["origin"] == "cliente":
        try:
            media_path = wa.download_media(ev["media_id"], ev["wa_id"])
        except Exception:
            media_path = None
        if media_path and ev.get("type") in ("audio", "voice"):
            spoken = brain.transcribe(media_path)
            if spoken:
                text = f"[áudio] {spoken}"

    saved = db.save_message(
        id=ev["id"], wa_id=ev["wa_id"], direction=ev["direction"], origin=ev["origin"],
        type=ev.get("type"), text=text, media_id=ev.get("media_id"), media_path=media_path, ts=ts,
    )
    if not saved:
        return False

    if ev["direction"] == "in":
        fields = {"last_in_at": max(ts, (contact or {}).get("last_in_at") or 0)}
        # Cliente voltou a falar depois de "perdido": reabre a negociação.
        if contact and contact.get("stage") == "perdido" and ev["origin"] == "cliente":
            fields["stage"] = "conversa"
        db.update_contact(ev["wa_id"], **fields)
        if is_new and ev["origin"] == "cliente":
            db.audit("lead_novo", {"wa_id": ev["wa_id"], "nome": ev.get("name")})
    else:
        db.update_contact(ev["wa_id"], last_out_at=max(ts, (contact or {}).get("last_out_at") or 0), attention=0,
                          attention_reason=None)
        if ev["origin"] == "equipe_app":
            # Você já respondeu pelo app: a sugestão pendente perdeu o sentido.
            with db.conn() as c:
                c.execute(
                    "UPDATE suggestions SET status='resolvida', decided_at=?, decided_by='app' "
                    "WHERE wa_id=? AND status='pendente'",
                    (db.now(), ev["wa_id"]),
                )
    return True


def handle_status(ev: dict):
    with db.conn() as c:
        c.execute("UPDATE messages SET status=?, billable=COALESCE(?, billable) WHERE id=?",
                  (ev.get("status"), None if ev.get("billable") is None else int(bool(ev["billable"])), ev["id"]))
    if ev.get("billable"):
        db.audit("mensagem_cobrada", ev)
        notify.notify(f"A Meta marcou uma mensagem como cobrável ({ev.get('pricing_type')}). Confira a cota.",
                      "atencao", "comercial", chave=f"cobravel:{ev.get('id')}")
    if ev.get("status") == "failed":
        db.audit("envio_falhou", ev)


# ---------- análise e rotinas ----------

def analyze_contact(wa_id: str, notify: bool = True) -> dict | None:
    contact = db.get_contact(wa_id)
    if not contact:
        return None
    msgs = db.history(wa_id, 40)
    now = db.now()
    # Conversa antiga (histórico importado): regras locais, para poupar o limite grátis do Groq.
    recent = bool(msgs) and now - (msgs[-1]["ts"] or 0) < 7 * 86400
    a = brain.analyze(contact, msgs, now, use_ai=recent)
    fields = {
        "stage": a["stage"], "temperature": a["temperature"], "interest": a.get("interest") or contact.get("interest"),
        "summary": a.get("summary"), "next_action": a.get("next_action"), "analyzed_at": now,
    }
    if a.get("value"):
        try:
            fields["value"] = float(a["value"])
        except (TypeError, ValueError):
            pass
    if a["stage"] in CLOSED and contact.get("stage") not in CLOSED:
        fields["closed_at"] = now
    if a["stage"] == "contrato_enviado" and not contact.get("contract_sent_at"):
        fields["contract_sent_at"] = now
    if a["stage"] == "perdido" and a.get("lost_reason"):
        fields["lost_reason"] = str(a["lost_reason"])[:120]
    if a["stage"] not in CLOSED:
        fields["followup_at"] = now + int(a.get("followup_hours") or 24) * 3600
    db.update_contact(wa_id, **fields)

    draft = (a.get("reply_draft") or "").strip()
    if a["needs_reply"] and draft and recent:
        sid = db.add_suggestion(wa_id, "resposta", "Resposta sugerida", a.get("reason", ""),
                                {"steps": [{"type": "text", "text": draft}]}, cost=1)
        if notify and a["temperature"] == "quente":
            _notify_suggestion(sid, wa_id, contact.get("name"), a, draft)
    db.audit("analise", {"wa_id": wa_id, "etapa": a["stage"], "temp": a["temperature"], "motor": a.get("engine")})
    return a


def _notify_suggestion(sid: int, wa_id: str, name: str | None, a: dict, draft: str):
    notify.notify(f"Lead quente: {name or wa_id} ({a['stage']}). Há uma resposta sugerida na fila.",
                  "atencao", "comercial", chave=f"sug:{sid}")


def pending_analysis() -> list[str]:
    """Contatos com mensagem nova e que já pararam de digitar há ANALYZE_AFTER_SECONDS."""
    cutoff = db.now() - settings.ANALYZE_AFTER_SECONDS
    with db.conn() as c:
        rows = c.execute(
            """SELECT c.wa_id FROM contacts c
               JOIN (SELECT wa_id, MAX(ts) last_ts FROM messages GROUP BY wa_id) m ON m.wa_id=c.wa_id
               WHERE m.last_ts <= ? AND (c.analyzed_at IS NULL OR c.analyzed_at < m.last_ts)
               ORDER BY m.last_ts DESC LIMIT 6""",
            (cutoff,),
        ).fetchall()
    return [r["wa_id"] for r in rows]


def flag_unanswered():
    """Marca quem está esperando resposta há mais de NO_REPLY_ALERT_MINUTES."""
    limit = db.now() - settings.NO_REPLY_ALERT_MINUTES * 60
    with db.conn() as c:
        rows = c.execute(
            """SELECT wa_id, name FROM contacts WHERE stage NOT IN ('assinado','perdido') AND attention=0
               AND last_in_at IS NOT NULL AND last_in_at < ? AND (last_out_at IS NULL OR last_out_at < last_in_at)""",
            (limit,),
        ).fetchall()
        for r in rows:
            c.execute("UPDATE contacts SET attention=1, attention_reason=? WHERE wa_id=?",
                      (f"sem resposta há mais de {settings.NO_REPLY_ALERT_MINUTES} min", r["wa_id"]))
    return [dict(r) for r in rows]


def due_followups() -> list[str]:
    """Leads em aberto cujo follow-up venceu e que não estão esperando resposta nossa."""
    now = db.now()
    with db.conn() as c:
        rows = c.execute(
            """SELECT wa_id FROM contacts WHERE stage NOT IN ('assinado','perdido') AND followup_at IS NOT NULL
               AND followup_at <= ? AND last_out_at IS NOT NULL AND (last_in_at IS NULL OR last_out_at >= last_in_at)
               AND wa_id NOT IN (SELECT wa_id FROM suggestions WHERE status='pendente')""",
            (now,),
        ).fetchall()
    return [r["wa_id"] for r in rows]


def create_followup(wa_id: str):
    contact = db.get_contact(wa_id) or {}
    msgs = db.history(wa_id, 40)
    a = brain.analyze(contact, msgs)
    text = (a.get("reply_draft") or "").strip() or (
        "Oi! Passando para saber se ficou alguma dúvida. Posso te ajudar a seguir? 😊")
    db.add_suggestion(wa_id, "followup", "Follow-up sugerido", f"lead parado: {a.get('reason', '')}",
                      {"steps": [{"type": "text", "text": text}]}, cost=1)
    # Cadência: contrato enviado -> 3h, 24h, 48h; demais -> a cada 2 dias. Nunca mais de 4 follow-ups seguidos.
    with db.conn() as c:
        streak = c.execute("SELECT COUNT(*) FROM suggestions WHERE wa_id=? AND kind='followup' AND created_at > ?",
                           (wa_id, contact.get("last_in_at") or 0)).fetchone()[0]
    if streak >= 4:
        db.update_contact(wa_id, followup_at=None, temperature="frio")
        return
    gap = {1: 21, 2: 24}.get(streak, 48) if contact.get("stage") == "contrato_enviado" else 48
    db.update_contact(wa_id, followup_at=db.now() + gap * 3600, temperature=a["temperature"])


def tick():
    for wa_id in pending_analysis():
        try:
            analyze_contact(wa_id)
        except Exception as e:
            db.audit("erro_analise", {"wa_id": wa_id, "erro": str(e)[:300]})
    flag_unanswered()
    for wa_id in due_followups()[:10]:
        try:
            create_followup(wa_id)
        except Exception as e:
            db.audit("erro_followup", {"wa_id": wa_id, "erro": str(e)[:300]})


def start_scheduler(interval: int = 20):
    def loop():
        n = 0
        while True:
            n += 1
            try:
                from . import routines
                routines.tick(n)
            except Exception as e:
                db.audit("erro_rotinas", str(e)[:300])
            if settings.COMMERCIAL_MONITOR:
                try:
                    tick()
                except Exception as e:
                    db.audit("erro_rotina", str(e)[:300])
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="friday-monitor").start()
