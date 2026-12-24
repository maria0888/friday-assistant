"""Banco SQLite da FRIDAY V5 — um arquivo só, sem servidor, sem custo."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts(
    wa_id TEXT PRIMARY KEY,
    name TEXT,
    stage TEXT DEFAULT 'novo',        -- novo | conversa | proposta | negociacao | contrato_enviado | assinado | perdido
    temperature TEXT DEFAULT 'morno', -- quente | morno | frio
    interest TEXT,                    -- o que a pessoa quer
    value REAL,                       -- valor estimado/fechado
    summary TEXT,
    next_action TEXT,
    followup_at INTEGER,
    origin TEXT,                      -- anúncio, indicação... (quando der para saber)
    analyzed_at INTEGER,
    closed_at INTEGER,
    contract_sent_at INTEGER,
    lost_reason TEXT,
    attention INTEGER DEFAULT 0,
    attention_reason TEXT,
    last_in_at INTEGER,
    last_out_at INTEGER,
    created_at INTEGER,
    updated_at INTEGER
);
CREATE TABLE IF NOT EXISTS messages(
    id TEXT PRIMARY KEY,
    wa_id TEXT NOT NULL,
    direction TEXT NOT NULL,          -- in | out
    origin TEXT NOT NULL,             -- cliente | equipe_app | friday_api | historico
    type TEXT,
    text TEXT,
    media_id TEXT,
    media_path TEXT,
    ts INTEGER,
    status TEXT,
    billable INTEGER
);
CREATE INDEX IF NOT EXISTS ix_msg_wa ON messages(wa_id, ts);
CREATE TABLE IF NOT EXISTS suggestions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wa_id TEXT NOT NULL,
    kind TEXT NOT NULL,               -- resposta | followup
    title TEXT,
    reason TEXT,
    payload TEXT,                     -- JSON com os passos a enviar
    cost INTEGER DEFAULT 0,           -- quantas mensagens da cota gastaria
    status TEXT DEFAULT 'pendente',   -- pendente | autorizada | recusada | enviada | falhou | copiada | expirada
    result TEXT,
    created_at INTEGER,
    decided_at INTEGER,
    decided_by TEXT
);
CREATE INDEX IF NOT EXISTS ix_sug_status ON suggestions(status);
CREATE TABLE IF NOT EXISTS quota(
    month TEXT PRIMARY KEY,
    used INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events(
    key TEXT PRIMARY KEY,
    ts INTEGER
);
CREATE TABLE IF NOT EXISTS audit(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    action TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS kv(
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def now() -> int:
    return int(time.time())


def _path() -> str:
    p = Path(settings.DATABASE_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


_DB_OVERRIDE: str | None = None


def use_database(path: str | None):
    """Usado pelos testes para apontar para um banco temporário."""
    global _DB_OVERRIDE
    _DB_OVERRIDE = path


@contextmanager
def conn():
    c = sqlite3.connect(_DB_OVERRIDE or _path(), timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=10000")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with conn() as c:
        c.executescript(SCHEMA)


def first_time(key: str) -> bool:
    """Idempotência: devolve True só na primeira vez que a chave aparece."""
    with conn() as c:
        try:
            c.execute("INSERT INTO events(key, ts) VALUES(?, ?)", (key, now()))
            return True
        except sqlite3.IntegrityError:
            return False


def audit(action: str, detail: dict | str = ""):
    if not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False)
    with conn() as c:
        c.execute("INSERT INTO audit(ts, action, detail) VALUES(?,?,?)", (now(), action, detail[:4000]))


def kv_get(key: str, default=None):
    with conn() as c:
        r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def kv_set(key: str, value):
    with conn() as c:
        c.execute(
            "INSERT INTO kv(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )


def upsert_contact(wa_id: str, name: str | None = None) -> dict:
    t = now()
    with conn() as c:
        c.execute(
            "INSERT INTO contacts(wa_id, name, created_at, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(wa_id) DO UPDATE SET name=COALESCE(excluded.name, contacts.name), updated_at=excluded.updated_at",
            (wa_id, name, t, t),
        )
        return dict(c.execute("SELECT * FROM contacts WHERE wa_id=?", (wa_id,)).fetchone())


def update_contact(wa_id: str, **fields):
    if not fields:
        return
    fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE contacts SET {cols} WHERE wa_id=?", (*fields.values(), wa_id))


def get_contact(wa_id: str) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM contacts WHERE wa_id=?", (wa_id,)).fetchone()
    return dict(r) if r else None


def save_message(**m) -> bool:
    """Grava a mensagem; devolve False se já existia (webhook repetido)."""
    cols = ["id", "wa_id", "direction", "origin", "type", "text", "media_id", "media_path", "ts", "status", "billable"]
    vals = [m.get(k) for k in cols]
    with conn() as c:
        try:
            c.execute(f"INSERT INTO messages({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
            return True
        except sqlite3.IntegrityError:
            return False


def history(wa_id: str, limit: int = 30) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM messages WHERE wa_id=? ORDER BY ts DESC LIMIT ?", (wa_id, limit)
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_suggestion(wa_id: str, kind: str, title: str, reason: str, payload: dict, cost: int) -> int:
    with conn() as c:
        # Não empilha sugestões iguais para o mesmo cliente.
        c.execute(
            "UPDATE suggestions SET status='expirada', decided_at=? WHERE wa_id=? AND status='pendente' AND kind=?",
            (now(), wa_id, kind),
        )
        cur = c.execute(
            "INSERT INTO suggestions(wa_id, kind, title, reason, payload, cost, created_at) VALUES(?,?,?,?,?,?,?)",
            (wa_id, kind, title, reason, json.dumps(payload, ensure_ascii=False), cost, now()),
        )
        return cur.lastrowid


def get_suggestion(sid: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM suggestions WHERE id=?", (sid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["payload"] = json.loads(d["payload"] or "{}")
    return d


def list_suggestions(status: str = "pendente", limit: int = 100) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT s.*, c.name, c.stage, c.temperature FROM suggestions s LEFT JOIN contacts c ON c.wa_id=s.wa_id "
            "WHERE s.status=? ORDER BY s.created_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d["payload"] or "{}")
        out.append(d)
    return out


def set_suggestion(sid: int, **fields):
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE suggestions SET {cols} WHERE id=?", (*fields.values(), sid))
