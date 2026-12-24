"""Avisos internos da FRIDAY (substitui o Telegram).

Cada aviso fica gravado no banco, aparece no painel (com notificação do navegador)
e entra no briefing falado. Nada sai do seu computador.
"""
import urllib.parse

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS avisos(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    nivel TEXT,        -- info | atencao | urgente
    tipo TEXT,         -- assinatura | pagamento | agenda | financeiro | computador | sistema | comercial
    texto TEXT,
    chave TEXT UNIQUE, -- evita repetir o mesmo aviso
    lido INTEGER DEFAULT 0
);
"""


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


def notify(texto: str, nivel: str = "info", tipo: str = "sistema", chave: str | None = None) -> bool:
    """Grava um aviso. Com `chave`, o mesmo aviso não é repetido."""
    try:
        with db.conn() as c:
            c.execute("INSERT INTO avisos(ts, nivel, tipo, texto, chave) VALUES(?,?,?,?,?)",
                      (db.now(), nivel, tipo, texto[:1000], chave))
        return True
    except Exception:
        return False


def listar(apenas_nao_lidos: bool = True, limite: int = 50) -> list[dict]:
    sql = "SELECT * FROM avisos" + (" WHERE lido=0" if apenas_nao_lidos else "") + " ORDER BY id DESC LIMIT ?"
    with db.conn() as c:
        return [dict(r) for r in c.execute(sql, (limite,))]


def marcar_lidos(ids: list[int] | None = None):
    with db.conn() as c:
        if ids:
            c.executemany("UPDATE avisos SET lido=1 WHERE id=?", [(i,) for i in ids])
        else:
            c.execute("UPDATE avisos SET lido=1")


def wa_link(numero: str, texto: str = "") -> str:
    url = f"https://wa.me/{''.join(ch for ch in str(numero) if ch.isdigit())}"
    return url + ("?text=" + urllib.parse.quote(texto) if texto else "")
