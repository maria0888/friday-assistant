"""FRIDAY V5 — assistente pessoal estilo J.A.R.V.I.S. da Syntax.

Rodar:  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
import hmac
import json
import os
import time

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

from . import (actions, agenda, agent, approvals, briefing, browser_bridge, db, finance, hostos, knowledge, monitor,
               notify, pcmonitor, quick, subscriptions)
from .config import BASE_DIR, settings
from .whatsapp.webhook import valid_signature

app = FastAPI(title="FRIDAY V5", docs_url=None, redoc_url=None, openapi_url=None)
DASH = BASE_DIR / "dashboard"


@app.on_event("startup")
def _startup():
    db.init_db()
    for mod in (knowledge, subscriptions, notify, actions, agenda, finance):
        mod.init()
    try:
        knowledge.sync_folder()
    except Exception as e:
        db.audit("erro_conhecimento", str(e)[:300])
    if os.getenv("FRIDAY_NO_BACKGROUND") != "1":
        monitor.start_scheduler()
    db.audit("inicio", {"comercial": settings.COMMERCIAL_MONITOR})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _auth(request: Request):
    key = request.headers.get("x-friday-key") or ""
    if not settings.ADMIN_SECRET or not hmac.compare_digest(key, settings.ADMIN_SECRET):
        raise HTTPException(401, "Chave inválida")


def _is_local(request: Request) -> bool:
    host = request.client.host if request.client else ""
    via_tunnel = any(h in request.headers for h in ("cf-connecting-ip", "x-forwarded-for"))
    return host in ("127.0.0.1", "::1", "localhost") and not via_tunnel


# ---------------- Meta (webhook) ----------------

@app.get("/webhook")
def verify(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and settings.WA_VERIFY_TOKEN and \
            hmac.compare_digest(p.get("hub.verify_token", ""), settings.WA_VERIFY_TOKEN):
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403, "Token de verificação inválido")


@app.post("/webhook")
async def receive(request: Request):
    raw = await request.body()
    if not valid_signature(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "Assinatura inválida")
    try:
        counts = monitor.handle_payload(json.loads(raw or b"{}"))
    except Exception as e:  # nunca devolver erro à Meta, senão ela reenvia em loop
        db.audit("erro_webhook", str(e)[:500])
        counts = {"erro": True}
    return {"ok": True, **counts}


# ---------------- Painel ----------------

@app.get("/")
def home():
    return FileResponse(DASH / "jarvis.html")


@app.get("/health")
def health():
    from . import cloudflare
    return {"status": "ok", "ia": bool(settings.GROQ_API_KEY), "cloudflare": cloudflare.configured(),
            "comercial_whatsapp": settings.COMMERCIAL_MONITOR, "pastas_projeto": len(actions.project_roots()),
            "extensao_chrome": browser_bridge.connected(), "sistema": hostos.name()}


@app.websocket("/ws/extensao")
async def ws_extension(ws: WebSocket):
    await browser_bridge.handle(ws)


@app.get("/api/briefing")
def api_briefing(request: Request):
    _auth(request)
    return briefing.build()


@app.post("/api/voz")
async def api_voice(request: Request, data: dict = Body(...)):
    """Fala o texto com a voz neural (mp3). Se falhar, o painel usa a voz do navegador."""
    _auth(request)
    from . import voice
    try:
        path = await voice.synth(data.get("texto") or "")
    except Exception as e:
        return JSONResponse({"erro": str(e)[:200]}, 503)
    return Response(path.read_bytes(), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/perguntar")
def api_ask(request: Request, data: dict = Body(...)):
    _auth(request)
    q = (data.get("pergunta") or "").strip()
    if not q:
        return {"resposta": "Não entendi. Pode repetir?"}
    rid = str(data.get("rid") or "")[:40]
    quick_answer = quick.match(q)
    if quick_answer:                       # comando rápido: responde na hora, sem IA
        agent._save_history(q, quick_answer["resposta"], ["comando_rapido"], quick_answer.get("acoes", []))
        return {"ferramentas": [], "acoes": [], "rapido": True, **quick_answer}

    def progress(etapa, texto, ferramenta=""):
        if rid:
            PROGRESS[rid] = {"etapa": etapa, "texto": texto, "ferramenta": ferramenta, "t": time.time(),
                             "passos": (PROGRESS.get(rid, {}).get("passos", []) + [texto])[-8:]}
    try:
        return agent.run(q, progress=progress)
    finally:
        PROGRESS.pop(rid, None)


PROGRESS: dict[str, dict] = {}


@app.get("/api/progresso/{rid}")
def api_progress(request: Request, rid: str):
    """O que a FRIDAY está fazendo agora (para a imagem do painel acompanhar o processamento)."""
    _auth(request)
    for k in [k for k, v in PROGRESS.items() if time.time() - v["t"] > 300]:
        PROGRESS.pop(k, None)
    return PROGRESS.get(rid) or {"etapa": "", "texto": "", "passos": []}


@app.post("/api/conversa/nova")
def api_new_chat(request: Request):
    _auth(request)
    agent.nova_conversa()
    return {"ok": True}


@app.get("/api/memoria")
def api_memory(request: Request):
    _auth(request)
    return {"memoria": agent._memoria(), "resumo": db.kv_get("agent_resumo", "")}


# ---------------- Confirmações ----------------

@app.get("/api/acoes")
def api_actions(request: Request):
    _auth(request)
    return {"pendentes": actions.pending(), "historico": actions.history()}


@app.post("/api/acoes/propor")
def api_action_propose(request: Request, data: dict = Body(...)):
    """O painel também pode propor ações (continuam precisando de confirmação)."""
    _auth(request)
    try:
        return actions.propose(str(data.get("tipo")), dict(data.get("params") or {}))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/navegador/abas")
def api_tabs(request: Request):
    _auth(request)
    try:
        return browser_bridge.call("listar_abas")
    except Exception as e:
        return JSONResponse({"erro": str(e)}, 503)


@app.post("/api/navegador/aparecer")
def api_show_panel(request: Request):
    """Traz o painel da FRIDAY para a frente (usado quando você chama "Friday")."""
    _auth(request)
    out = {}
    try:
        out["aba"] = browser_bridge.call("focar_painel", {"port": settings.PORT}, timeout=8)
    except Exception as e:
        out["aba_erro"] = str(e)[:150]
    # O Windows às vezes só pisca a barra de tarefas; pedir a ele para ativar a janela "FRIDAY" resolve.
    out["janela"] = hostos.activate_window("FRIDAY") if _is_local(request) else False
    return out


@app.get("/api/navegador/aba")
def api_tab_read(request: Request, id: int | None = None):
    _auth(request)
    try:
        return browser_bridge.call("ler_aba", {"id": id} if id else {})
    except Exception as e:
        return JSONResponse({"erro": str(e)}, 503)


@app.post("/api/acoes/{aid}/confirmar")
def api_action_ok(request: Request, aid: int):
    _auth(request)
    a = next((x for x in actions.pending() if x["id"] == aid), None)
    # Abrir programas/sites e rodar comandos só com o painel aberto no próprio PC.
    if a and a["tipo"] in ("abrir_programa", "abrir_site", "executar_comando", "escrever_arquivo", "abrir_aba",
                           "fechar_aba", "focar_aba", "clicar", "preencher", "piloto_clicar", "piloto_digitar") and not _is_local(request):
        return JSONResponse({"ok": False, "erro": "Por segurança, essa ação só pode ser confirmada no próprio computador."}, 403)
    return actions.confirm(aid)


@app.post("/api/acoes/{aid}/recusar")
def api_action_no(request: Request, aid: int):
    _auth(request)
    return actions.reject(aid)


# ---------------- Avisos ----------------

@app.get("/api/avisos")
def api_alerts(request: Request, todos: bool = False):
    _auth(request)
    return notify.listar(not todos, 100)


@app.post("/api/avisos/lidos")
def api_alerts_read(request: Request, data: dict = Body(default={})):
    _auth(request)
    notify.marcar_lidos(data.get("ids"))
    return {"ok": True}


# ---------------- Agenda ----------------

@app.get("/api/agenda")
def api_agenda(request: Request, dias: int = 7):
    _auth(request)
    return agenda.upcoming(max(1, min(dias, 62)))


@app.post("/api/agenda")
def api_agenda_add(request: Request, data: dict = Body(...)):
    _auth(request)
    try:
        return agenda.create(data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/agenda/{eid}/apagar")
def api_agenda_del(request: Request, eid: int):
    _auth(request)
    agenda.delete(eid)
    return {"ok": True}


@app.post("/api/agenda/sincronizar")
def api_agenda_sync(request: Request):
    _auth(request)
    return {"eventos": agenda.sync_ics()}


# ---------------- Financeiro ----------------

@app.get("/api/financeiro")
def api_fin(request: Request):
    _auth(request)
    return finance.month()


@app.post("/api/financeiro")
def api_fin_add(request: Request, data: dict = Body(...)):
    _auth(request)
    try:
        return finance.add(data)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/financeiro/{lid}/pagar")
def api_fin_pay(request: Request, lid: int):
    _auth(request)
    return finance.pay(lid)


@app.post("/api/financeiro/{lid}/apagar")
def api_fin_del(request: Request, lid: int):
    _auth(request)
    finance.delete(lid)
    return {"ok": True}


@app.post("/api/financeiro/importar")
def api_fin_csv(request: Request, data: dict = Body(...)):
    _auth(request)
    return {"importados": finance.import_csv(data.get("csv") or "")}


# ---------------- Computador ----------------

@app.get("/api/computador")
def api_pc(request: Request):
    _auth(request)
    return pcmonitor.stats()


# ---------------- Conhecimento ----------------

@app.get("/api/conhecimento")
def api_kb(request: Request, q: str = ""):
    _auth(request)
    return {"categorias": knowledge.stats(), "resultados": knowledge.search(q, 10) if q else []}


@app.post("/api/conhecimento")
def api_kb_add(request: Request, data: dict = Body(...)):
    _auth(request)
    if not (data.get("conteudo") or "").strip():
        raise HTTPException(400, "conteúdo vazio")
    return {"ok": True, "trechos": knowledge.add(data.get("titulo") or "Nota", data["conteudo"], category=data.get("categoria") or "nota")}


@app.post("/api/conhecimento/sincronizar")
def api_kb_sync(request: Request):
    _auth(request)
    return knowledge.sync_folder()


# ---------------- Assinaturas de Coexistence ----------------

@app.get("/api/assinaturas")
def api_subs(request: Request):
    _auth(request)
    return {"resumo": subscriptions.summary(), "assinantes": subscriptions.list_all(),
            "relatorio": subscriptions.daily_report(force=False)}


@app.post("/api/assinaturas")
def api_subs_create(request: Request, data: dict = Body(...)):
    _auth(request)
    try:
        return subscriptions.create(data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/assinaturas/conexoes")
def api_signup_connections(request: Request):
    """Conexões gravadas pelo Worker de Embedded Signup (D1), marcando quais já estão ligadas a um cliente."""
    _auth(request)
    from . import cloudflare
    if not cloudflare.d1_configured():
        return {"configurado": False, "conexoes": []}
    try:
        rows = cloudflare.signup_connections()
    except Exception as e:
        return {"configurado": True, "erro": str(e)[:200], "conexoes": []}
    by_waba = {a["waba_id"]: a["nome"] for a in subscriptions.list_all() if a.get("waba_id")}
    seen, out = set(), []
    for r in rows:
        if r["waba_id"] in seen:
            continue
        seen.add(r["waba_id"])
        out.append({**r, "cliente": by_waba.get(r["waba_id"])})
    return {"configurado": True, "conexoes": out}


@app.get("/api/assinaturas/{sid}")
def api_sub(request: Request, sid: int):
    _auth(request)
    a = subscriptions.get(sid)
    if not a:
        raise HTTPException(404, "não encontrado")
    return a


@app.post("/api/assinaturas/{sid}")
def api_sub_update(request: Request, sid: int, data: dict = Body(...)):
    _auth(request)
    return subscriptions.update(sid, data)


@app.post("/api/assinaturas/{sid}/checar")
def api_sub_check(request: Request, sid: int):
    _auth(request)
    return subscriptions.check(sid)


@app.post("/api/cobrancas/{cid}/pagar")
def api_pay(request: Request, cid: int, data: dict = Body(default={})):
    _auth(request)
    return subscriptions.register_payment(charge_id=cid, valor=data.get("valor"), metodo=data.get("metodo") or "manual")


@app.post("/api/cobrancas/{cid}/renovada")
def api_renewed(request: Request, cid: int):
    _auth(request)
    return subscriptions.mark_renewed(cid)


@app.get("/api/cobrancas/{cid}/mensagem")
def api_bill_msg(request: Request, cid: int):
    _auth(request)
    with db.conn() as c:
        ch = c.execute("SELECT * FROM cobrancas WHERE id=?", (cid,)).fetchone()
    if not ch:
        raise HTTPException(404, "cobrança não encontrada")
    a = subscriptions.get(ch["assinante_id"])
    text = subscriptions.billing_text(a, dict(ch))
    return {"texto": text, "link": notify.wa_link(a["telefone"], text) if a.get("telefone") else None}


@app.post("/webhooks/pagamento")
async def payment_hook(request: Request):
    """Webhook genérico de pagamento. Proteja com o cabeçalho X-Friday-Payment-Secret."""
    secret = request.headers.get("x-friday-payment-secret", "")
    if not settings.PAYMENT_WEBHOOK_SECRET or not hmac.compare_digest(secret, settings.PAYMENT_WEBHOOK_SECRET):
        raise HTTPException(401, "segredo inválido")
    data = await request.json()
    sid = data.get("assinante_id")
    if not sid and data.get("cliente"):
        a = subscriptions.find_by_name(str(data["cliente"]))
        sid = a["id"] if a else None
    if not sid:
        raise HTTPException(404, "cliente não identificado")
    try:
        ch = subscriptions.register_payment(assinante_id=int(sid), competencia=data.get("competencia"),
                                            valor=data.get("valor"), metodo=data.get("metodo") or "webhook")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "cobranca": ch}


# ---------------- Comercial pelo WhatsApp (desligado por padrão) ----------------

@app.get("/api/sugestoes")
def api_suggestions(request: Request, status: str = "pendente"):
    _auth(request)
    return db.list_suggestions(status) if settings.COMMERCIAL_MONITOR else []


@app.post("/api/sugestoes/{sid}/autorizar")
def api_approve(request: Request, sid: int, data: dict = Body(default={})):
    _auth(request)
    try:
        return approvals.approve(sid, via=data.get("via", "app"), edited_text=data.get("texto"), who="painel")
    except approvals.Refused as e:
        return JSONResponse({"ok": False, "erro": str(e)}, status_code=409)
