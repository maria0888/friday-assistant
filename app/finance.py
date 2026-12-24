"""Financeiro pessoal/da empresa — simples, local e gratuito.

Entradas e saídas, contas a pagar com vencimento, categorias e resumo do mês.
As mensalidades pagas das assinaturas entram sozinhas como "entrada".
Também importa extrato em CSV (data;descrição;valor) exportado do banco.
"""
import csv
import io
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, notify
from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS lancamentos(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL,           -- entrada | saida
    valor REAL NOT NULL,
    categoria TEXT,
    descricao TEXT,
    data TEXT,                    -- AAAA-MM-DD (quando aconteceu / foi pago)
    vencimento TEXT,              -- AAAA-MM-DD (para contas a pagar/receber)
    pago INTEGER DEFAULT 1,
    origem TEXT UNIQUE,           -- evita duplicar (cobranca:ID, csv:hash...)
    criado_em INTEGER
);
"""


def today() -> date:
    return datetime.now(ZoneInfo(settings.TIMEZONE)).date()


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


def _money(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "0").replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def add(p: dict) -> dict:
    tipo = (p.get("tipo") or "saida").lower()
    if tipo not in ("entrada", "saida"):
        raise ValueError("tipo deve ser entrada ou saida")
    valor = abs(_money(p.get("valor")))
    pago = 1 if p.get("pago", not p.get("vencimento")) in (True, 1, "1", "true", "sim") else 0
    with db.conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO lancamentos(tipo, valor, categoria, descricao, data, vencimento, pago, origem, criado_em) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (tipo, valor, p.get("categoria") or "Geral", p.get("descricao") or "", p.get("data") or (None if not pago else today().isoformat()),
             p.get("vencimento"), pago, p.get("origem"), db.now()))
        lid = cur.lastrowid if cur.rowcount else c.execute("SELECT id FROM lancamentos WHERE origem=?", (p.get("origem"),)).fetchone()[0]
        return dict(c.execute("SELECT * FROM lancamentos WHERE id=?", (lid,)).fetchone())


def pay(lid: int) -> dict:
    with db.conn() as c:
        c.execute("UPDATE lancamentos SET pago=1, data=? WHERE id=?", (today().isoformat(), lid))
        return dict(c.execute("SELECT * FROM lancamentos WHERE id=?", (lid,)).fetchone())


def delete(lid: int):
    with db.conn() as c:
        c.execute("DELETE FROM lancamentos WHERE id=?", (lid,))


def month(ref: date | None = None) -> dict:
    ref = ref or today()
    m = ref.strftime("%Y-%m")
    with db.conn() as c:
        def one(sql, *a):
            r = c.execute(sql, a).fetchone()
            return r[0] or 0
        ent = one("SELECT SUM(valor) FROM lancamentos WHERE tipo='entrada' AND pago=1 AND substr(data,1,7)=?", m)
        sai = one("SELECT SUM(valor) FROM lancamentos WHERE tipo='saida' AND pago=1 AND substr(data,1,7)=?", m)
        cats = [dict(r) for r in c.execute(
            "SELECT categoria, SUM(valor) total FROM lancamentos WHERE tipo='saida' AND pago=1 AND substr(data,1,7)=? "
            "GROUP BY categoria ORDER BY total DESC LIMIT 6", (m,))]
        lim = (ref + timedelta(days=7)).isoformat()
        a_pagar = [dict(r) for r in c.execute(
            "SELECT * FROM lancamentos WHERE tipo='saida' AND pago=0 AND vencimento<=? ORDER BY vencimento", (lim,))]
        a_receber = one("SELECT SUM(valor) FROM lancamentos WHERE tipo='entrada' AND pago=0")
        ultimos = [dict(r) for r in c.execute("SELECT * FROM lancamentos ORDER BY COALESCE(data, vencimento) DESC, id DESC LIMIT 30")]
    try:
        from . import subscriptions
        a_receber += subscriptions.summary()["a_receber_mes"]
    except Exception:
        pass
    return {"mes": m, "entradas": ent, "saidas": sai, "saldo": ent - sai, "categorias": cats,
            "a_pagar_7d": a_pagar, "a_receber": a_receber, "ultimos": ultimos}


def import_csv(text: str) -> int:
    """CSV com colunas data;descricao;valor (valor negativo = saída). Aceita ; ou ,"""
    import hashlib
    sample = text[:2000]
    dialect = csv.Sniffer().sniff(sample, delimiters=";,") if sample else csv.excel
    n = 0
    for row in csv.reader(io.StringIO(text), dialect):
        if len(row) < 3:
            continue
        d, desc, val = row[0].strip(), row[1].strip(), row[2].strip()
        try:
            v = _money(val)
            dt = datetime.strptime(d, "%d/%m/%Y").date().isoformat() if "/" in d else date.fromisoformat(d).isoformat()
        except Exception:
            continue  # cabeçalho ou linha inválida
        h = hashlib.sha1(f"{dt}|{desc}|{v}".encode()).hexdigest()[:16]
        before = add({"tipo": "entrada" if v > 0 else "saida", "valor": abs(v), "descricao": desc, "data": dt,
                      "categoria": "Extrato", "pago": True, "origem": f"csv:{h}"})
        n += 1 if before else 0
    return n


def alerts():
    t = today()
    with db.conn() as c:
        rows = c.execute("SELECT * FROM lancamentos WHERE tipo='saida' AND pago=0 AND vencimento<=?",
                         ((t + timedelta(days=1)).isoformat(),)).fetchall()
    for r in rows:
        d = (date.fromisoformat(r["vencimento"]) - t).days
        quando = "venceu" if d < 0 else ("vence hoje" if d == 0 else "vence amanhã")
        notify.notify(f"Conta {quando}: {r['descricao']} — R$ {r['valor']:.2f}.", "urgente" if d < 0 else "atencao",
                      "financeiro", chave=f"conta:{r['id']}:{t.isoformat()}")
