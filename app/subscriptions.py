"""Assinaturas de Coexistence da Syntax.

Você cadastra cada cliente (advogado/escritório) com: valor, dia do pagamento e onde está a
extensão de conexão (URL no domínio da Syntax, Worker e/ou projeto do Pages na Cloudflare).

A FRIDAY:
  - todo mês cria a mensalidade e marca atraso;
  - avisa X dias antes, no dia e depois do vencimento (e lembra da renovação mensal);
  - checa a conexão de cada cliente (página no ar, Worker sem erros, deploy do Pages ok,
    e, se informado, o número na Meta) e monta o relatório diário, cliente por cliente.
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from . import cloudflare, db, notify
from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS assinantes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,            -- escritório / advogado
    contato TEXT,                  -- nome da pessoa responsável
    telefone TEXT,
    email TEXT,
    plano TEXT,
    valor REAL DEFAULT 0,
    dia_vencimento INTEGER DEFAULT 10,
    inicio TEXT,                   -- AAAA-MM-DD
    status TEXT DEFAULT 'ativo',   -- ativo | suspenso | cancelado
    url TEXT,                      -- página da extensão no domínio da Syntax
    worker TEXT,                   -- nome do Worker na Cloudflare
    pages_projeto TEXT,            -- nome do projeto no Cloudflare Pages
    phone_number_id TEXT,          -- (opcional) número do cliente na Meta
    waba_id TEXT,
    conexao TEXT DEFAULT 'desconhecida',   -- estavel | atencao | caiu | desconhecida
    conexao_detalhe TEXT,
    conexao_checada_em INTEGER,
    ultima_atividade INTEGER,
    notas TEXT,
    criado_em INTEGER
);
CREATE TABLE IF NOT EXISTS cobrancas(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assinante_id INTEGER NOT NULL,
    competencia TEXT NOT NULL,     -- AAAA-MM
    valor REAL,
    vencimento TEXT,               -- AAAA-MM-DD
    status TEXT DEFAULT 'aberta',  -- aberta | paga | atrasada | cancelada
    pago_em INTEGER,
    metodo TEXT,
    renovada INTEGER DEFAULT 0,    -- você já renovou a conexão deste mês?
    UNIQUE(assinante_id, competencia)
);
CREATE TABLE IF NOT EXISTS conexao_eventos(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assinante_id INTEGER,
    ts INTEGER,
    tipo TEXT,
    detalhe TEXT
);
"""

INACTIVE_WARN_DAYS = 10  # o Coexistence pede abrir o app Business pelo menos a cada 13 dias
FIELDS = {"nome", "contato", "telefone", "email", "plano", "valor", "dia_vencimento", "inicio", "status", "url",
          "worker", "pages_projeto", "phone_number_id", "waba_id", "notas"}


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(assinantes)")}
        for col in ("contato", "inicio", "url", "worker", "pages_projeto"):
            if col not in cols:
                c.execute(f"ALTER TABLE assinantes ADD COLUMN {col} TEXT")
        if "renovada" not in {r[1] for r in c.execute("PRAGMA table_info(cobrancas)")}:
            c.execute("ALTER TABLE cobrancas ADD COLUMN renovada INTEGER DEFAULT 0")


def today() -> date:
    return datetime.now(ZoneInfo(settings.TIMEZONE)).date()


def fmt_date(iso: str | None) -> str:
    return "—" if not iso else f"{iso[8:10]}/{iso[5:7]}"


# ---------------- cadastro ----------------

def _clean(data: dict) -> dict:
    d = {k: v for k, v in data.items() if k in FIELDS}
    for k in ("url", "worker", "pages_projeto", "phone_number_id", "waba_id"):
        if k in d and not d[k]:
            d[k] = None
    return d


def create(data: dict) -> dict:
    d = {k: v for k, v in _clean(data).items() if v not in (None, "")}
    if not d.get("nome"):
        raise ValueError("nome é obrigatório")
    d["criado_em"] = db.now()
    d.setdefault("inicio", today().isoformat())
    with db.conn() as c:
        sid = c.execute(f"INSERT INTO assinantes({','.join(d)}) VALUES({','.join('?' * len(d))})", list(d.values())).lastrowid
    generate_charges()
    return get(sid)


def update(sid: int, data: dict) -> dict:
    d = _clean(data)
    if d:
        with db.conn() as c:
            c.execute(f"UPDATE assinantes SET {', '.join(f'{k}=?' for k in d)} WHERE id=?", (*d.values(), sid))
    generate_charges()
    return get(sid)


def get(sid: int) -> dict | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM assinantes WHERE id=?", (sid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["cobrancas"] = [dict(x) for x in c.execute(
            "SELECT * FROM cobrancas WHERE assinante_id=? ORDER BY competencia DESC LIMIT 12", (sid,))]
        d["eventos"] = [dict(x) for x in c.execute(
            "SELECT * FROM conexao_eventos WHERE assinante_id=? ORDER BY ts DESC LIMIT 15", (sid,))]
    return d


def find_by_name(name: str) -> dict | None:
    with db.conn() as c:
        r = c.execute("SELECT id FROM assinantes WHERE nome LIKE ? OR contato LIKE ? ORDER BY status='ativo' DESC LIMIT 1",
                      (f"%{name}%", f"%{name}%")).fetchone()
    return get(r["id"]) if r else None


def list_all() -> list[dict]:
    with db.conn() as c:
        rows = c.execute("""
            SELECT a.*,
              (SELECT COUNT(*) FROM cobrancas b WHERE b.assinante_id=a.id AND b.status='atrasada') atrasadas,
              (SELECT SUM(valor) FROM cobrancas b WHERE b.assinante_id=a.id AND b.status='atrasada') valor_atrasado,
              (SELECT MIN(vencimento) FROM cobrancas b WHERE b.assinante_id=a.id AND b.status IN ('aberta','atrasada')) proximo_venc
            FROM assinantes a
            ORDER BY CASE a.status WHEN 'ativo' THEN 0 WHEN 'suspenso' THEN 1 ELSE 2 END,
                     CASE a.conexao WHEN 'caiu' THEN 0 WHEN 'atencao' THEN 1 ELSE 2 END, a.nome""").fetchall()
    return [dict(r) for r in rows]


# ---------------- cobranças ----------------

def _due(year: int, month: int, day: int) -> date:
    """Dia do vencimento no mês; 31 em mês curto vira o último dia."""
    day = max(1, min(int(day), 31))
    while day > 28:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1
    return date(year, month, day)


def generate_charges(ref: date | None = None) -> int:
    ref = ref or today()
    comp = ref.strftime("%Y-%m")
    created = 0
    with db.conn() as c:
        for a in c.execute("SELECT id, valor, dia_vencimento FROM assinantes WHERE status='ativo'").fetchall():
            venc = _due(ref.year, ref.month, int(a["dia_vencimento"] or 10)).isoformat()
            created += c.execute("INSERT OR IGNORE INTO cobrancas(assinante_id, competencia, valor, vencimento) VALUES(?,?,?,?)",
                                 (a["id"], comp, a["valor"], venc)).rowcount
        c.execute("UPDATE cobrancas SET status='atrasada' WHERE status='aberta' AND vencimento < ?", (ref.isoformat(),))
    return created


def register_payment(charge_id: int | None = None, assinante_id: int | None = None, competencia: str | None = None,
                     valor: float | None = None, metodo: str = "manual") -> dict:
    with db.conn() as c:
        if charge_id is None:
            q = "SELECT * FROM cobrancas WHERE assinante_id=? AND status IN ('aberta','atrasada')"
            args: list = [assinante_id]
            if competencia:
                q += " AND competencia=?"
                args.append(competencia)
            r = c.execute(q + " ORDER BY competencia LIMIT 1", args).fetchone()
            if not r:
                raise ValueError("nenhuma mensalidade em aberto para este cliente")
            charge_id = r["id"]
        c.execute("UPDATE cobrancas SET status='paga', pago_em=?, metodo=?, valor=COALESCE(?, valor) WHERE id=?",
                  (db.now(), metodo, valor, charge_id))
        ch = dict(c.execute("SELECT * FROM cobrancas WHERE id=?", (charge_id,)).fetchone())
        nome = c.execute("SELECT nome FROM assinantes WHERE id=?", (ch["assinante_id"],)).fetchone()["nome"]
    # Entra no financeiro automaticamente
    try:
        from . import finance
        finance.add({"tipo": "entrada", "valor": ch["valor"], "categoria": "Assinaturas Coexistence",
                     "descricao": f"Mensalidade {nome} {ch['competencia']}", "data": today().isoformat(),
                     "pago": True, "origem": f"cobranca:{charge_id}"})
    except Exception:
        pass
    notify.notify(f"Pagamento registrado: {nome}, {brl(ch['valor'])} ({ch['competencia']}). Lembre de renovar a conexão.",
                  "info", "pagamento", chave=f"pago:{charge_id}")
    db.audit("pagamento", ch)
    return ch


def pay_by_name(name: str, valor=None, metodo: str = "manual") -> str:
    a = find_by_name(name)
    if not a:
        raise ValueError(f"cliente '{name}' não encontrado")
    register_payment(assinante_id=a["id"], valor=valor, metodo=metodo)
    return a["nome"]


def mark_renewed(charge_id: int) -> dict:
    with db.conn() as c:
        c.execute("UPDATE cobrancas SET renovada=1 WHERE id=?", (charge_id,))
        return dict(c.execute("SELECT * FROM cobrancas WHERE id=?", (charge_id,)).fetchone())


def brl(v) -> str:
    return "R$ " + f"{float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def first_name(a: dict) -> str:
    parts = (a.get("contato") or a["nome"]).split()
    if parts and parts[0].lower().rstrip(".") in ("dr", "dra", "doutor", "doutora", "sr", "sra") and len(parts) > 1:
        return " ".join(parts[:2])
    return parts[0] if parts else ""


def pix_block(a: dict, ch: dict) -> str:
    """Chave Pix + copia e cola com o valor exato da mensalidade."""
    from . import pix
    if not pix.configured():
        return "[CHAVE PIX]"
    try:
        code = pix.copia_e_cola(ch["valor"], txid=f"SYN{ch['assinante_id']}M{ch['competencia'].replace('-', '')}")
    except Exception:
        return f"Chave Pix: {settings.PIX_KEY}"
    return f"Chave Pix: {settings.PIX_KEY}\n\nPix copia e cola (já com o valor):\n{code}"


def billing_text(a: dict, ch: dict) -> str:
    nome = first_name(a)
    pixtxt = pix_block(a, ch)
    if ch["status"] == "atrasada":
        return (f"Olá, {nome}! Tudo bem? A mensalidade da conexão WhatsApp Coexistence ({brl(ch['valor'])}, "
                f"vencida em {fmt_date(ch['vencimento'])}) ainda consta em aberto. Consegue verificar hoje para manter "
                f"a conexão ativa?\n\n{pixtxt}")
    return (f"Olá, {nome}! Passando para lembrar que a mensalidade da conexão WhatsApp Coexistence "
            f"({brl(ch['valor'])}) vence em {fmt_date(ch['vencimento'])}. Qualquer dúvida, estou à disposição!\n\n{pixtxt}")


def payments_calendar(days: int = 30) -> list[dict]:
    """Vencimentos em aberto até `days` dias à frente (inclui atrasados)."""
    lim = (today() + timedelta(days=days)).isoformat()
    with db.conn() as c:
        return [dict(r) for r in c.execute(
            """SELECT b.id, b.vencimento, b.valor, b.status, b.renovada, a.id assinante_id, a.nome, a.telefone, a.contato
               FROM cobrancas b JOIN assinantes a ON a.id=b.assinante_id
               WHERE b.status IN ('aberta','atrasada') AND b.vencimento<=? ORDER BY b.vencimento""", (lim,))]


# ---------------- conexão ----------------

def known_phone_ids() -> set[str]:
    with db.conn() as c:
        return {r[0] for r in c.execute("SELECT phone_number_id FROM assinantes WHERE phone_number_id IS NOT NULL")}


def touch(phone_number_id: str, ts: int | None = None):
    """Webhook de um número de cliente chegou: conta como atividade (o conteúdo não é guardado)."""
    with db.conn() as c:
        c.execute("UPDATE assinantes SET ultima_atividade=MAX(COALESCE(ultima_atividade,0), ?) WHERE phone_number_id=?",
                  (ts or db.now(), phone_number_id))


def account_event(waba_id: str | None, phone_number_id: str | None, event: str, detail: str):
    with db.conn() as c:
        r = c.execute("SELECT id, nome FROM assinantes WHERE (phone_number_id=? AND ?<>'') OR (waba_id=? AND ?<>'')",
                      (phone_number_id, phone_number_id or "", waba_id, waba_id or "")).fetchone()
        if not r:
            return
        c.execute("INSERT INTO conexao_eventos(assinante_id, ts, tipo, detalhe) VALUES(?,?,?,?)",
                  (r["id"], db.now(), event, detail[:1000]))
    if any(k in (event or "").upper() for k in ("OFFBOARD", "DISCONNECT", "REMOVED", "BANNED", "RESTRICT", "DISABLE")):
        _set_connection(r["id"], "caiu", f"Meta avisou: {event}")
    notify.notify(f"Evento da Meta para {r['nome']}: {event}", "atencao", "assinatura")


def _set_connection(sid: int, state: str, detail: str):
    with db.conn() as c:
        prev = c.execute("SELECT nome, conexao FROM assinantes WHERE id=?", (sid,)).fetchone()
        c.execute("UPDATE assinantes SET conexao=?, conexao_detalhe=?, conexao_checada_em=? WHERE id=?",
                  (state, detail, db.now(), sid))
        changed = prev and prev["conexao"] != state
        if changed:
            c.execute("INSERT INTO conexao_eventos(assinante_id, ts, tipo, detalhe) VALUES(?,?,?,?)",
                      (sid, db.now(), f"{prev['conexao']} → {state}", detail))
    if changed and state in ("caiu", "atencao"):
        notify.notify(f"Conexão de {prev['nome']}: {'CAIU' if state == 'caiu' else 'atenção'}. {detail}",
                      "urgente" if state == "caiu" else "atencao", "assinatura")
    elif changed and prev["conexao"] in ("caiu", "atencao") and state == "estavel":
        notify.notify(f"Conexão de {prev['nome']} voltou ao normal.", "info", "assinatura")


def evaluate(checks: dict, last_activity: int | None, now: int) -> tuple[str, str]:
    """Junta todas as verificações em um estado: estavel | atencao | caiu | desconhecida."""
    problems, warnings, oks = [], [], []
    h = checks.get("pagina")
    if h:
        if not h.get("ok"):
            problems.append(f"página fora do ar ({h.get('status') or h.get('erro', 'sem resposta')})")
        elif h.get("ms", 0) > 5000:
            warnings.append(f"página lenta ({h['ms']} ms)")
        else:
            oks.append("página no ar")
    w = checks.get("worker")
    if w:
        if w.get("erro_consulta"):
            warnings.append(f"não consegui ler o Worker: {w['erro_consulta']}")
        elif w.get("existe") is False:
            problems.append("Worker não encontrado na Cloudflare")
        elif w.get("taxa_erro", 0) >= 30:
            problems.append(f"Worker com {w['taxa_erro']}% de erros nas últimas 24h")
        elif w.get("taxa_erro", 0) >= 5:
            warnings.append(f"Worker com {w['taxa_erro']}% de erros nas últimas 24h")
        else:
            oks.append(f"Worker ok ({w.get('requisicoes', 0)} acessos/24h)")
    p = checks.get("pages")
    if p:
        if p.get("erro_consulta"):
            warnings.append(f"não consegui ler o Pages: {p['erro_consulta']}")
        elif p.get("status") not in ("success", None):
            problems.append(f"último deploy do Pages: {p.get('status')}")
        else:
            oks.append("deploy do Pages ok")
    s1 = checks.get("signup")
    if s1:
        if s1.get("erro_consulta"):
            warnings.append(f"não consegui ler o D1: {s1['erro_consulta']}")
        else:
            sess = s1.get("sessao")
            if not sess:
                problems.append("nenhuma conexão desta WABA no Embedded Signup")
            else:
                if sess.get("status") != "connected":
                    problems.append(f"signup com status '{sess.get('status')}'" + (f": {sess['last_error'][:120]}" if sess.get("last_error") else ""))
                elif sess.get("last_error"):
                    warnings.append(f"último erro registrado: {sess['last_error'][:120]}")
                exp = sess.get("token_expires_at")
                if exp:
                    try:
                        exp_ts = datetime.fromisoformat(exp.replace("Z", "+00:00")).timestamp()
                        dias = (exp_ts - now) / 86400
                        if dias < 0:
                            problems.append("o token da conexão EXPIROU — refaça/renove o Embedded Signup")
                        elif dias < 7:
                            warnings.append(f"o token da conexão expira em {int(dias)} dia(s) — renove")
                    except ValueError:
                        pass
                if sess.get("status") == "connected" and not problems:
                    oks.append("conectado no Embedded Signup")
            au = s1.get("ultimo_account_update") or {}
            ev = str(au.get("evento") or "").upper()
            if any(k in ev for k in ("OFFBOARD", "DISCONNECT", "REMOVED", "BANNED", "RESTRICT", "DISABLE")):
                problems.append(f"a Meta avisou {ev} em {au.get('quando')}")
    m = checks.get("meta")
    if m:
        if m.get("erro_consulta"):
            problems.append(f"Meta não respondeu sobre o número: {m['erro_consulta']}")
        else:
            st = str(m.get("status") or "").upper()
            if st and st != "CONNECTED":
                problems.append(f"número na Meta: {st}")
            if m.get("is_on_biz_app") is False:
                problems.append("o número saiu do app WhatsApp Business (coexistence desfeito)")
            q = str(m.get("quality_rating") or "").upper()
            if q == "RED":
                problems.append("qualidade do número VERMELHA")
            elif q == "YELLOW":
                warnings.append("qualidade do número AMARELA")
            if not problems:
                oks.append("número conectado na Meta")
    if last_activity:
        days = (now - last_activity) / 86400
        if days >= 13:
            problems.append(f"sem atividade há {int(days)} dias (limite do coexistence: 13)")
        elif days >= INACTIVE_WARN_DAYS:
            warnings.append(f"sem atividade há {int(days)} dias — peça para abrir o app Business")
    if problems:
        return "caiu", "; ".join(problems + warnings)
    if warnings:
        return "atencao", "; ".join(warnings)
    if oks:
        return "estavel", "; ".join(oks)
    return "desconhecida", "cadastre a URL, o Worker ou o projeto do Pages para eu poder monitorar"


def _meta_number(pnid: str) -> dict:
    token = settings.WA_PARTNER_TOKEN or settings.WA_ACCESS_TOKEN
    if not token:
        return {}
    try:
        r = httpx.get(f"https://graph.facebook.com/{settings.WA_GRAPH_VERSION}/{pnid}",
                      params={"fields": "status,quality_rating,is_on_biz_app,verified_name"},
                      headers={"Authorization": f"Bearer {token}"}, timeout=20)
        if r.status_code >= 300:
            return {"erro_consulta": f"HTTP {r.status_code}"}
        return r.json()
    except Exception as e:
        return {"erro_consulta": str(e)[:120]}


_worker_cache: dict = {}


def _worker_check(name: str) -> dict:
    """Um Worker atende todos os clientes: a checagem é feita uma vez a cada 10 min e reaproveitada."""
    import time as _t
    hit = _worker_cache.get(name)
    if hit and _t.time() - hit[0] < 600:
        return hit[1]
    try:
        names = set(cloudflare.list_workers())
        res = {"existe": False} if name not in names else {"existe": True, **cloudflare.worker_stats(name)}
    except Exception as e:
        res = {"erro_consulta": str(e)[:120]}
    _worker_cache[name] = (_t.time(), res)
    return res


def _sqlite_ts(v: str | None) -> int | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00").replace(" ", "T"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=ZoneInfo("UTC"))  # CURRENT_TIMESTAMP do D1 é UTC
        return int(d.timestamp())
    except ValueError:
        return None


def run_checks(a: dict) -> dict:
    checks: dict = {}
    if a.get("url"):
        checks["pagina"] = cloudflare.http_check(a["url"])
    if a.get("waba_id") and cloudflare.d1_configured():
        try:
            checks["signup"] = cloudflare.signup_status(a["waba_id"])
            last = _sqlite_ts(checks["signup"].get("ultimo_evento"))
            if last:
                with db.conn() as c:
                    c.execute("UPDATE assinantes SET ultima_atividade=MAX(COALESCE(ultima_atividade,0), ?) WHERE id=?", (last, a["id"]))
                a["ultima_atividade"] = max(a.get("ultima_atividade") or 0, last)
        except Exception as e:
            checks["signup"] = {"erro_consulta": str(e)[:120]}
    worker = a.get("worker") or settings.SIGNUP_WORKER
    if cloudflare.configured() and worker:
        checks["worker"] = _worker_check(worker)
    if a.get("pages_projeto") and cloudflare.configured():
        try:
            checks["pages"] = cloudflare.pages_latest(a["pages_projeto"])
        except Exception as e:
            checks["pages"] = {"erro_consulta": str(e)[:120]}
    if a.get("phone_number_id"):
        m = _meta_number(a["phone_number_id"])
        if m:
            checks["meta"] = m
    return checks


def check(sid: int) -> dict:
    a = get(sid)
    if not a:
        raise ValueError("assinante não encontrado")
    checks = run_checks(a)
    state, detail = evaluate(checks, a.get("ultima_atividade") or None, db.now())
    _set_connection(sid, state, detail)
    return {"conexao": state, "detalhe": detail, "verificacoes": checks}


def check_all(min_interval: int = 3 * 3600) -> int:
    with db.conn() as c:
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM assinantes WHERE status='ativo' AND (conexao_checada_em IS NULL OR conexao_checada_em < ?)",
            (db.now() - min_interval,))]
    for sid in ids:
        try:
            check(sid)
        except Exception as e:
            db.audit("erro_conexao", {"id": sid, "erro": str(e)[:200]})
    return len(ids)


# ---------------- relatório e avisos ----------------

def payment_alerts():
    """Avisos de pagamento: X dias antes, no dia e em atraso (um por dia, sem repetir)."""
    t = today()
    for p in payments_calendar(settings.PAYMENT_WARN_DAYS):
        venc = date.fromisoformat(p["vencimento"])
        dias = (venc - t).days
        if dias < 0:
            txt, nivel = f"{p['nome']} está com a mensalidade atrasada há {-dias} dia(s): {brl(p['valor'])}.", "urgente"
        elif dias == 0:
            txt, nivel = f"Hoje é dia de pagamento de {p['nome']}: {brl(p['valor'])}. Depois de receber, renove a conexão.", "atencao"
        else:
            txt, nivel = f"O pagamento de {p['nome']} ({brl(p['valor'])}) vence em {dias} dia(s), dia {fmt_date(p['vencimento'])}.", "info"
        notify.notify(txt, nivel, "pagamento", chave=f"pag:{p['id']}:{t.isoformat()}")


def daily_report(force: bool = False) -> list[str]:
    """Relatório cliente por cliente: conexão e pagamento. Gera um aviso por dia."""
    lines = []
    for a in [x for x in list_all() if x["status"] == "ativo"]:
        icon = {"estavel": "🟢", "atencao": "🟡", "caiu": "🔴"}.get(a["conexao"], "⚪")
        pay = ""
        if a["atrasadas"]:
            pay = f" · {a['atrasadas']} mensalidade(s) em atraso"
        elif a["proximo_venc"]:
            pay = f" · próximo pagamento {fmt_date(a['proximo_venc'])}"
        label = {"estavel": "estável", "atencao": "atenção", "caiu": "caiu", "desconhecida": "sem dados"}.get(a["conexao"], a["conexao"])
        lines.append(f"{icon} {a['nome']}: {label}{(' — ' + a['conexao_detalhe']) if a['conexao'] != 'estavel' and a['conexao_detalhe'] else ''}{pay}")
    now = datetime.now(ZoneInfo(settings.TIMEZONE))
    if lines and (force or now.hour >= settings.DAILY_REPORT_HOUR):
        notify.notify("Relatório das assinaturas:\n" + "\n".join(lines), "info", "assinatura",
                      chave=f"relatorio:{today().isoformat()}")
    return lines


def summary() -> dict:
    comp = today().strftime("%Y-%m")
    with db.conn() as c:
        def one(sql, *a):
            r = c.execute(sql, a).fetchone()
            return r[0] if r and r[0] is not None else 0
        s = {
            "ativos": one("SELECT COUNT(*) FROM assinantes WHERE status='ativo'"),
            "mrr": one("SELECT SUM(valor) FROM assinantes WHERE status='ativo'"),
            "inadimplentes": one("SELECT COUNT(DISTINCT assinante_id) FROM cobrancas WHERE status='atrasada'"),
            "valor_atrasado": one("SELECT SUM(valor) FROM cobrancas WHERE status='atrasada'"),
            "recebido_mes": one("SELECT SUM(valor) FROM cobrancas WHERE status='paga' AND competencia=?", comp),
            "a_receber_mes": one("SELECT SUM(valor) FROM cobrancas WHERE status IN ('aberta','atrasada') AND competencia=?", comp),
            "renovar": one("SELECT COUNT(*) FROM cobrancas WHERE status='paga' AND renovada=0 AND competencia=?", comp),
            "conexoes": {r["conexao"]: r["n"] for r in c.execute(
                "SELECT conexao, COUNT(*) n FROM assinantes WHERE status='ativo' GROUP BY conexao")},
            "problemas": [dict(r) for r in c.execute(
                """SELECT id, nome, conexao, conexao_detalhe FROM assinantes WHERE status='ativo'
                   AND conexao IN ('caiu','atencao') ORDER BY conexao='caiu' DESC LIMIT 6""")],
        }
    t = today()
    cal = payments_calendar(settings.PAYMENT_WARN_DAYS)
    s["pagam_hoje"] = [p for p in cal if p["vencimento"] == t.isoformat()]
    s["vencendo"] = [p for p in cal if p["vencimento"] > t.isoformat()]
    s["atrasados"] = [p for p in cal if p["vencimento"] < t.isoformat()]
    return s


def tick():
    generate_charges()
    check_all()
    payment_alerts()
    daily_report()
