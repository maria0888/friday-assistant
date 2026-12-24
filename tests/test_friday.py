import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

import platform

import pytest

os.environ["FRIDAY_NO_BACKGROUND"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import actions, agenda, approvals, db, finance, knowledge, monitor, notify, quota, subscriptions  # noqa: E402
from app.whatsapp import webhook  # noqa: E402

BIZ = "5582999990000"
CLI = "5582988887777"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path):
    db.use_database(str(tmp_path / "t.db"))
    db.init_db()
    for m in (knowledge, subscriptions, notify, actions, agenda, finance):
        m.init()
    object.__setattr__(monitor.settings, "COMMERCIAL_MONITOR", True)
    yield
    object.__setattr__(monitor.settings, "COMMERCIAL_MONITOR", False)
    db.use_database(None)


def inbound(text, mid, ts=None, name="Maria", wa=CLI, mtype="text"):
    m = {"from": wa, "id": mid, "timestamp": str(ts or int(time.time())), "type": mtype}
    m[mtype] = {"body": text} if mtype == "text" else {"id": "media1"}
    return {"object": "whatsapp_business_account", "entry": [{"id": "W", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": BIZ, "phone_number_id": "1"},
        "contacts": [{"wa_id": wa, "profile": {"name": name}}], "messages": [m]}}]}]}


def echo(text, mid, ts=None, wa=CLI):
    return {"object": "whatsapp_business_account", "entry": [{"id": "W", "changes": [{"field": "smb_message_echoes", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": BIZ, "phone_number_id": "1"},
        "message_echoes": [{"from": BIZ, "to": wa, "id": mid, "timestamp": str(ts or int(time.time())),
                            "type": "text", "text": {"body": text}}]}}]}]}


def test_signature(monkeypatch):
    monkeypatch.setattr(webhook.settings.__class__, "WA_APP_SECRET", "segredo", raising=False)
    object.__setattr__(webhook.settings, "WA_APP_SECRET", "segredo")
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"segredo", body, hashlib.sha256).hexdigest()
    assert webhook.valid_signature(body, sig)
    assert not webhook.valid_signature(body, "sha256=errado")
    assert not webhook.valid_signature(body, None)
    object.__setattr__(webhook.settings, "WA_APP_SECRET", "")


def test_parse_all_fields():
    hist = {"entry": [{"changes": [{"field": "history", "value": {"metadata": {"display_phone_number": BIZ}, "history": [{
        "threads": [{"id": CLI, "messages": [
            {"from": CLI, "id": "h1", "timestamp": "100", "type": "text", "text": {"body": "oi"}},
            {"from": BIZ, "to": CLI, "id": "h2", "timestamp": "101", "type": "text", "text": {"body": "olá!"}}]}]}]}}]}]}
    ev = webhook.parse(hist)
    assert [e["direction"] for e in ev] == ["in", "out"] and all(e["wa_id"] == CLI for e in ev)
    assert webhook.parse(echo("tudo bem?", "e1"))[0]["origin"] == "equipe_app"
    st = {"entry": [{"changes": [{"field": "messages", "value": {"statuses": [
        {"id": "x", "recipient_id": CLI, "status": "delivered", "timestamp": "1", "pricing": {"billable": False}}]}}]}]}
    assert webhook.parse(st)[0]["billable"] is False
    sync = {"entry": [{"changes": [{"field": "smb_app_state_sync", "value": {"state_sync": [
        {"type": "contact", "contact": {"full_name": "João", "phone_number": "+55 82 9777-6666"}, "action": "add"}]}}]}]}
    ev = webhook.parse(sync)[0]
    assert (ev["kind"], ev["wa_id"], ev["name"], ev["action"]) == ("contact", "558297776666", "João", "add")
    assert subscriptions._due(2027, 2, 31).isoformat() == "2027-02-28"
    assert subscriptions._due(2027, 3, 5).isoformat() == "2027-03-05"


def test_monitor_never_sends_and_creates_suggestion():
    old = int(time.time()) - 600
    r = monitor.handle_payload(inbound("Oi, quanto custa? Quero fechar", "m1", ts=old))
    assert r["mensagens"] == 1
    assert monitor.handle_payload(inbound("Oi, quanto custa? Quero fechar", "m1", ts=old))["repetidos"] == 1
    assert monitor.pending_analysis() == [CLI]
    a = monitor.analyze_contact(CLI, notify=False)
    assert a["needs_reply"] and a["temperature"] == "quente"
    sug = db.list_suggestions()
    assert len(sug) == 1 and sug[0]["cost"] == 1
    # nada foi enviado: só a mensagem do cliente existe
    assert [m["direction"] for m in db.history(CLI)] == ["in"]
    assert quota.used() == 0


def test_reply_from_app_resolves_suggestion():
    old = int(time.time()) - 600
    monitor.handle_payload(inbound("Bom dia, queria informação", "m1", ts=old))
    monitor.analyze_contact(CLI, notify=False)
    assert db.list_suggestions()
    monitor.handle_payload(echo("Bom dia! Como posso ajudar?", "e1"))
    assert db.list_suggestions() == []
    assert db.list_suggestions("resolvida")


def test_approve_via_app_is_free_and_via_api_respects_window_and_quota():
    monitor.handle_payload(inbound("quero o contrato, manda o link", "m1", ts=int(time.time()) - 300))
    monitor.analyze_contact(CLI, notify=False)
    sid = db.list_suggestions()[0]["id"]
    r = approvals.approve(sid, via="app", edited_text="Segue o link: [LINK]")
    assert r["link"].startswith(f"https://wa.me/{CLI}?text=") and quota.used() == 0

    monitor.handle_payload(inbound("e aí?", "m2", ts=int(time.time()) - 200))
    monitor.analyze_contact(CLI, notify=False)
    sid2 = db.list_suggestions()[0]["id"]
    r2 = approvals.approve(sid2, via="api")  # DRY_RUN padrão: simula
    assert r2["ids"][0].startswith("dryrun") and quota.used() == 1

    # janela fechada (cliente falou há mais de 24h)
    monitor.handle_payload(inbound("oi", "m3", ts=int(time.time()) - 30 * 3600, wa="5511911112222", name="Ana"))
    monitor.analyze_contact("5511911112222", notify=False)
    sid3 = [s for s in db.list_suggestions() if s["wa_id"] == "5511911112222"]
    if sid3:
        with pytest.raises(approvals.Refused):
            approvals.approve(sid3[0]["id"], via="api")


def test_quota_cap(monkeypatch):
    with db.conn() as c:
        c.execute("INSERT INTO quota(month, used) VALUES(?, ?)", (quota.month_key(), quota.settings.monthly_cap))
    assert quota.remaining() == 0 and not quota.can_spend(1)
    assert quota.status()["orcamento_diario"] == 0


def test_stage_detection_contract():
    monitor.handle_payload(inbound("pronto, já assinei o contrato", "m1", ts=int(time.time()) - 300))
    a = monitor.analyze_contact(CLI, notify=False)
    assert a["stage"] == "assinado"
    assert db.get_contact(CLI)["closed_at"]


def test_knowledge_search_without_accents(tmp_path, monkeypatch):
    knowledge.add("Tabela de honorários", "Aposentadoria rural: honorários de 30% dos atrasados, sem custo inicial.")
    hits = knowledge.search("quanto é o honorario da aposentadoria?")
    assert hits and "30%" in hits[0]["body"]
    monkeypatch.setattr(knowledge, "KB_DIR", tmp_path / "kb")
    (tmp_path / "kb").mkdir()
    (tmp_path / "kb" / "faq.md").write_text("Atendemos todo o Nordeste por WhatsApp.", encoding="utf-8")
    assert knowledge.sync_folder()["trechos_novos"] == 1
    assert knowledge.search("nordeste")
    (tmp_path / "kb" / "faq.md").unlink()
    knowledge.sync_folder()
    assert not knowledge.search("nordeste")


def test_agent_pc_actions_only_propose():
    from app import agent
    r = agent.TOOLS["abrir_programa"][0](nome="calculadora")
    assert r["aguardando_confirmacao"] and actions.pending()[0]["tipo"] == "abrir_programa"
    actions.reject(r["id"])
    assert actions.pending() == []


def test_subscriptions_billing_and_health():
    from datetime import date
    a = subscriptions.create({"nome": "Silva Advocacia", "contato": "Dra. Ana", "telefone": "+55 82 98888-1111",
                              "valor": 197, "dia_vencimento": 5, "url": "https://signup.syntax.com.br/silva"})
    subscriptions.generate_charges(date(2026, 12, 20))
    ch = [c for c in subscriptions.get(a["id"])["cobrancas"] if c["competencia"] == "2026-12"][0]
    assert ch["status"] == "atrasada" and ch["vencimento"] == "2026-12-05"
    assert "vencida" in subscriptions.billing_text(a, ch) and "Ana" in subscriptions.billing_text(a, ch)
    subscriptions.register_payment(charge_id=ch["id"], metodo="pix")
    assert subscriptions.summary()["inadimplentes"] == 0
    # pagamento entra no financeiro automaticamente
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM lancamentos WHERE tipo='entrada' AND valor=197").fetchone()[0] == 1
    assert subscriptions.summary()["renovar"] in (0, 1)

    now = int(time.time())
    ok = {"pagina": {"ok": True, "status": 200, "ms": 300}, "worker": {"existe": True, "requisicoes": 50, "erros": 0, "taxa_erro": 0}}
    assert subscriptions.evaluate(ok, now, now)[0] == "estavel"
    assert subscriptions.evaluate({"pagina": {"ok": False, "status": 522}}, None, now)[0] == "caiu"
    assert subscriptions.evaluate({"worker": {"existe": True, "taxa_erro": 8.0}}, None, now)[0] == "atencao"
    assert subscriptions.evaluate({"pages": {"status": "failure"}}, None, now)[0] == "caiu"
    assert subscriptions.evaluate({"meta": {"status": "CONNECTED", "is_on_biz_app": False}}, None, now)[0] == "caiu"
    assert subscriptions.evaluate({}, now - 11 * 86400, now)[0] == "atencao"
    assert subscriptions.evaluate({}, None, now)[0] == "desconhecida"


def test_payment_alerts_and_daily_report():
    t = subscriptions.today()
    subscriptions.create({"nome": "Costa & Lima", "valor": 250, "dia_vencimento": t.day})
    subscriptions.payment_alerts()
    subscriptions.payment_alerts()  # não duplica
    alerts = [a for a in notify.listar() if a["tipo"] == "pagamento"]
    assert len(alerts) == 1 and "Hoje é dia de pagamento" in alerts[0]["texto"]
    assert any("Costa & Lima" in l for l in subscriptions.daily_report(force=True))
    assert subscriptions.summary()["pagam_hoje"]


def test_actions_need_confirmation(tmp_path, monkeypatch):
    from app import agent
    monkeypatch.setattr(actions.settings.__class__, "PROJECTS_DIRS", str(tmp_path), raising=False)
    object.__setattr__(actions.settings, "PROJECTS_DIRS", str(tmp_path))
    try:
        r = agent.TOOLS["escrever_arquivo"][0](caminho="novo.py", conteudo="print(1)")
        assert r["aguardando_confirmacao"] and not (tmp_path / "novo.py").exists()
        assert actions.confirm(r["id"])["ok"] and (tmp_path / "novo.py").read_text() == "print(1)"
        assert not actions.confirm(r["id"])["ok"]  # não executa duas vezes
        r2 = agent.TOOLS["executar_comando"][0](comando="echo oi")
        actions.reject(r2["id"])
        assert not actions.confirm(r2["id"])["ok"]
        with pytest.raises(PermissionError):
            actions.inside_projects("../../etc/passwd")
            (tmp_path / ".env").write_text("SEGREDO=1")
        assert "erro" in agent.t_ler_arquivo(".env")
        ev = agent.TOOLS["criar_evento"][0](titulo="Reunião Dr. Silva", inicio="2026-12-21 15:00")
        actions.confirm(ev["id"])
        assert any(e["titulo"] == "Reunião Dr. Silva" for e in agenda.between(__import__("datetime").date(2026, 12, 21), __import__("datetime").date(2026, 12, 21)))
    finally:
        object.__setattr__(actions.settings, "PROJECTS_DIRS", "")


def test_ics_and_finance():
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:abc@google\nDTSTART:20261221T180000Z\nSUMMARY:Audiência\\, fórum\nEND:VEVENT\nEND:VCALENDAR"
    ev = agenda.parse_ics(ics)
    assert ev[0]["inicio"] == "2026-12-21 15:00" and ev[0]["titulo"] == "Audiência, fórum"
    finance.add({"tipo": "saida", "valor": "1.234,50", "descricao": "Servidor", "vencimento": subscriptions.today().isoformat()})
    m = finance.month()
    assert m["a_pagar_7d"][0]["valor"] == 1234.5
    finance.alerts()
    assert any(a["tipo"] == "financeiro" for a in notify.listar())
    n = finance.import_csv("data;descricao;valor\n18/12/2026;PIX recebido;500,00\n18/12/2026;Conta de luz;-150,00\n")
    assert n == 2


def test_commercial_off_ignores_own_number():
    object.__setattr__(monitor.settings, "COMMERCIAL_MONITOR", False)
    r = monitor.handle_payload(inbound("mensagem pessoal", "p1"))
    assert r.get("ignorados") == 1 and db.history(CLI) == []


def test_client_number_traffic_is_not_read(monkeypatch):
    subscriptions.create({"nome": "Loja X", "valor": 99, "phone_number_id": "PN_CLIENTE"})
    object.__setattr__(monitor.settings, "WA_PHONE_NUMBER_ID", "PN_MEU")
    try:
        p = inbound("mensagem privada do cliente do assinante", "mx")
        p["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = "PN_CLIENTE"
        r = monitor.handle_payload(p)
        assert r["assinantes"] == 1 and r["mensagens"] == 0
        assert db.history(CLI) == []
        assert subscriptions.list_all()[0]["ultima_atividade"]
        # account_update de desconexão derruba o status
        upd = {"entry": [{"id": "WABA1", "changes": [{"field": "account_update", "value": {
            "event": "PARTNER_REMOVED", "phone_number": {"id": "PN_CLIENTE"}}}]}]}
        monitor.handle_payload(upd)
        assert subscriptions.list_all()[0]["conexao"] == "caiu"
    finally:
        object.__setattr__(monitor.settings, "WA_PHONE_NUMBER_ID", "")


def test_pix_copia_e_cola():
    from app import pix
    # Exemplo de referência do manual do BR Code (chave aleatória, sem valor)
    ref = pix.copia_e_cola(None, txid="***", chave="123e4567-e12b-12d1-a456-426655440000", nome="Fulano de Tal", cidade="BRASILIA")
    assert ref == "00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-426655440000" \
                  "5204000053039865802BR5913Fulano de Tal6008BRASILIA62070503***63041D3D"
    code = pix.copia_e_cola(197, txid="SYN1M202612", chave="pix@syntax.com.br", nome="Syntax", cidade="Maceió")
    assert "5406197.00" in code and code[-4:] == pix.crc16(code[:-4])
    object.__setattr__(pix.settings, "PIX_KEY", "pix@syntax.com.br")
    try:
        a = subscriptions.create({"nome": "Rocha Trabalhista", "contato": "Dr. Pedro", "valor": 197, "dia_vencimento": 1})
        ch = subscriptions.get(a["id"])["cobrancas"][0]
        txt = subscriptions.billing_text(a, ch)
        assert "Dr. Pedro" in txt and "pix@syntax.com.br" in txt and "br.gov.bcb.pix" in txt
    finally:
        object.__setattr__(pix.settings, "PIX_KEY", "")


def test_signup_d1_health(monkeypatch):
    from app import cloudflare
    now = int(time.time())
    base = {"sessao": {"status": "connected", "phone_number_id": "PN1", "last_error": None, "token_expires_at": None}}
    assert subscriptions.evaluate({"signup": base}, now, now)[0] == "estavel"
    bad = {"sessao": {"status": "failed", "last_error": "OAuth recusado", "token_expires_at": None}}
    assert subscriptions.evaluate({"signup": bad}, None, now)[0] == "caiu"
    exp = {"sessao": {"status": "connected", "token_expires_at": "2000-01-01T00:00:00Z"}}
    st, det = subscriptions.evaluate({"signup": exp}, now, now)
    assert st == "caiu" and "EXPIROU" in det
    off = {**base, "ultimo_account_update": {"evento": "PARTNER_REMOVED", "quando": "2026-12-18 10:00:00"}}
    assert subscriptions.evaluate({"signup": off}, now, now)[0] == "caiu"
    assert subscriptions.evaluate({"signup": {"sessao": None}}, None, now)[0] == "caiu"

    # fluxo completo com D1 simulado: último evento há 11 dias -> atenção
    old = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - 11 * 86400))
    monkeypatch.setattr(cloudflare, "d1_configured", lambda: True)
    monkeypatch.setattr(cloudflare, "configured", lambda: False)
    monkeypatch.setattr(cloudflare, "signup_status", lambda w: {**base, "ultimo_evento": old, "eventos_14d": 3})
    a = subscriptions.create({"nome": "Lima Previdenciário", "valor": 197, "waba_id": "WABA9"})
    r = subscriptions.check(a["id"])
    assert r["conexao"] == "atencao" and "11 dias" in r["detalhe"]
    with pytest.raises(ValueError):
        cloudflare.d1_query("DELETE FROM signup_sessions")


def test_chrome_extension_bridge(monkeypatch, tmp_path):
    import threading
    from fastapi.testclient import TestClient
    from app import browser_bridge, main, agent
    object.__setattr__(browser_bridge.settings, "EXTENSION_KEY", "chave-ext")
    try:
        with TestClient(main.app) as client:
            # conexão de fora do PC é recusada
            with client.websocket_connect("/ws/extensao") as ws:
                with pytest.raises(Exception):
                    ws.receive_text()
            monkeypatch.setattr(browser_bridge, "_is_local", lambda ws: True)
            # chave errada é recusada
            with client.websocket_connect("/ws/extensao") as ws:
                ws.send_json({"key": "errada"})
                assert ws.receive_json()["tipo"] == "erro"
            with client.websocket_connect("/ws/extensao") as ws:
                ws.send_json({"key": "chave-ext", "navegador": "Chrome"})
                assert ws.receive_json()["tipo"] == "ok"
                assert browser_bridge.connected()
                out = {}
                t = threading.Thread(target=lambda: out.update(r=agent.t_abas()))
                t.start()
                cmd = ws.receive_json()
                assert cmd["comando"] == "listar_abas"
                ws.send_json({"id": cmd["id"], "ok": True, "resultado": {"abas": [{"id": 7, "titulo": "Cloudflare", "url": "https://dash.cloudflare.com", "ativa": True}]}})
                t.join(5)
                assert out["r"]["abas"][0]["id"] == 7
                # clicar NÃO executa: vira pedido de confirmação
                t2 = threading.Thread(target=lambda: out.update(p=agent.TOOLS["clicar"][0](id=7, texto="Deploy")))
                t2.start()
                cmd2 = ws.receive_json()              # só a leitura do título da aba
                assert cmd2["comando"] == "listar_abas"
                ws.send_json({"id": cmd2["id"], "ok": True, "resultado": {"abas": [{"id": 7, "titulo": "Cloudflare", "url": "x", "ativa": True}]}})
                t2.join(5)
                assert out["p"]["aguardando_confirmacao"] and "Cloudflare" in out["p"]["descricao"]
                # ao confirmar, aí sim o clique vai para a extensão
                t3 = threading.Thread(target=lambda: out.update(c=actions.confirm(out["p"]["id"])))
                t3.start()
                cmd3 = ws.receive_json()
                assert cmd3["comando"] == "clicar" and cmd3["args"]["texto"] == "Deploy"
                ws.send_json({"id": cmd3["id"], "ok": True, "resultado": {"ok": True, "clicado": "deploy"}})
                t3.join(5)
                assert out["c"]["ok"] and "deploy" in out["c"]["resultado"]
            assert not browser_bridge.connected()
            assert "erro" in agent.t_abas()
    finally:
        object.__setattr__(browser_bridge.settings, "EXTENSION_KEY", "")


def test_wsl_helpers(monkeypatch):
    from app import hostos, pcmonitor
    hostos.is_wsl.cache_clear()
    monkeypatch.setattr(hostos, "is_wsl", lambda: True)
    assert hostos.win_to_wsl(r"C:\Users\Usuario\OneDrive\Desktop\Projetos") == "/mnt/c/Users/Usuario/OneDrive/Desktop/Projetos"
    assert hostos.win_to_wsl("/home/x") == "/home/x"
    w = {"maquina": "MEUPC", "sistema": "Microsoft Windows 11", "cpu": 23, "ram_total": 16e9, "ram_livre": 4e9,
         "boot": "2026-12-19T08:00:00.0000000-03:00", "discos": [{"unidade": "C:", "total": 500e9, "livre": 50e9}],
         "procs": [{"nome": "chrome", "mem": 1.5e9}], "bateria": None}
    s = pcmonitor._from_windows(w)
    assert s["maquina"] == "MEUPC" and s["ram_pct"] == 75.0 and s["discos"][0]["usado_pct"] == 90.0
    assert s["top_programas"][0] == {"nome": "chrome", "mem_mb": 1500, "cpu": 0}
    assert "Computador precisa" in pcmonitor.health_line(s) or "atenção" in pcmonitor.health_line(s)


def test_friday_window_title():
    from app import hostos
    assert hostos._is_friday_title("FRIDAY")
    assert hostos._is_friday_title("FRIDAY - Google Chrome")
    assert hostos._is_friday_title("FRIDAY - Microsoft\u200b Edge")
    assert not hostos._is_friday_title("Projetos")
    assert not hostos._is_friday_title("FRIDAY_V5 - Explorador de Arquivos")
    assert not hostos._is_friday_title("FRIDAY.pyw - Visual Studio Code")


def test_wake_capture_stops_after_silence():
    from array import array
    from app import wake
    loud = array("h", [3000, -3000] * (wake.BLOCK // 2)).tobytes()
    quiet = array("h", [0] * wake.BLOCK).tobytes()
    cap = wake.Capture(noise=200, wait_s=1.0, silence_s=0.5)
    for b in [quiet] * 3 + [loud] * 5:
        cap.feed(b)
    assert not cap.done.is_set()
    for b in [quiet] * 5:
        cap.feed(b)
    assert cap.done.is_set()
    wav = cap.result()
    assert wav[:4] == b"RIFF" and len(wav) > 13 * wake.BLOCK * 2


def test_wake_capture_gives_up_without_speech():
    from array import array
    from app import wake
    quiet = array("h", [10] * wake.BLOCK).tobytes()
    cap = wake.Capture(noise=200, wait_s=0.9)
    for _ in range(9):
        cap.feed(quiet)
    assert cap.done.is_set() and cap.result() is None


def test_agent_memory_history_and_effort(monkeypatch):
    from app import agent
    assert agent.t_lembrar("Michelle paga dia 10 por Pix")["ok"]
    agent.t_lembrar("Igor paga dia 15")
    assert [m["id"] for m in agent._memoria()] == [1, 2]
    agent.t_esquecer(1)
    assert [m["fato"] for m in agent._memoria()] == ["Igor paga dia 15"]
    called = []
    monkeypatch.setattr(agent, "_summarize", lambda old: called.append(len(old)))
    for i in range(13):
        agent._save_history(f"pergunta {i}", f"resposta {i}", ["agenda"], [])
    h = db.kv_get("agent_history")
    assert called and len(h) == agent.HIST_KEEP and "consultei: agenda" in h[-1]["content"]
    old = agent.settings.GROQ_REASONING
    object.__setattr__(agent.settings, "GROQ_REASONING", "auto")
    try:
        assert agent._effort("qual a máxima hoje?") == "low"
        assert agent._effort("adiciona a Michelle e o Igor no saldo, e depois me lembra da reunião") == "medium"
    finally:
        object.__setattr__(agent.settings, "GROQ_REASONING", old)


def test_quick_commands_without_ai(monkeypatch):
    from app import quick
    assert quick.match("Friday, que horas são?")["resposta"].startswith("São ")
    assert quick.match("que dia é hoje")["resposta"].startswith("Hoje é ")
    pressed = []
    monkeypatch.setattr(quick, "_key", lambda name, times=1: pressed.append((name, times)))
    assert quick.match("aumenta o volume")["resposta"] == "Aumentei o volume." and pressed == [("vol_up", 5)]
    monkeypatch.setenv("APPS", '{"vscode": "code"}')
    r = quick.match("abre o vscode")
    assert r["acoes"] and "Abrir o programa" in r["acoes"][0]["descricao"]
    assert actions.pending()[-1]["tipo"] == "abrir_programa"       # continua pedindo confirmação
    assert quick.match("abre o programa que eu uso pra editar video") is None
    assert quick.match("me explica como funciona o webhook da meta") is None


def test_brain_payloads():
    from app import agent
    gpt5 = agent._payload({"model": "gpt-5-mini", "url": "https://api.openai.com/v1"}, [], "low")
    assert "temperature" not in gpt5 and gpt5["max_completion_tokens"] and gpt5["reasoning_effort"] == "low"
    groq = agent._payload({"model": "openai/gpt-oss-120b", "url": "https://api.groq.com/openai/v1", "groq": True}, [], "medium")
    assert groq["reasoning_effort"] == "medium" and groq["temperature"] == 0.3
    ds = agent._payload({"model": "deepseek-chat", "url": "https://api.deepseek.com"}, [], "low")
    assert "reasoning_effort" not in ds and ds["max_tokens"] == 1500


def test_voice_id(tmp_path):
    from app.wake import VoiceID
    v = VoiceID(tmp_path / "v.json")
    assert v.accepts(None) == (True, 1.0)            # sem cadastro: atende qualquer voz
    d = v.save([[1, 0, 0.1], [0.9, 0.1, 0.1], [1, 0.05, 0]])
    assert v.enrolled() and 0.25 <= d["limiar"] <= 0.75
    assert v.accepts([1, 0.02, 0.05])[0]
    assert not v.accepts([0, 1, 0])[0]
    assert not v.accepts(None)[0]
    assert VoiceID(tmp_path / "v.json").enrolled()


def test_pilot_needs_confirmation_and_windows():
    from app import pilot, agent
    r = agent.TOOLS["piloto_clicar"][0](janela="Bloco de Notas", elemento="Salvar")
    assert r["aguardando_confirmacao"]
    if platform.system() != "Windows":
        with pytest.raises(RuntimeError):
            pilot.ler()
    with pytest.raises(PermissionError):
        pilot.clicar("Banco", "Campo de senha")


def test_progress_endpoint():
    from fastapi.testclient import TestClient
    from app import main
    client = TestClient(main.app)
    old = main.settings.ADMIN_SECRET
    object.__setattr__(main.settings, "ADMIN_SECRET", "teste-chave")
    h = {"X-Friday-Key": "teste-chave"}
    main.PROGRESS["abc"] = {"etapa": "ferramenta", "texto": "Consultando a agenda", "passos": [], "t": __import__("time").time()}
    assert client.get("/api/progresso/abc", headers=h).json()["texto"] == "Consultando a agenda"
    r = client.post("/api/perguntar", headers=h, json={"pergunta": "que horas são", "rid": "x1"}).json()
    object.__setattr__(main.settings, "ADMIN_SECRET", old)
    assert r["rapido"] and r["resposta"].startswith("São")


def test_gemma_payload_has_no_reasoning_param():
    from app import agent
    g = agent._payload({"model": "gemma-4-31b-it", "url": "https://generativelanguage.googleapis.com/v1beta/openai"}, [], "low")
    assert "reasoning_effort" not in g and g["max_tokens"] == 1500
