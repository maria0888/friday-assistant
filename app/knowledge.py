"""Base de conhecimento da FRIDAY — local, gratuita, sem limite de tamanho prático.

Fontes:
  1. Arquivos .txt / .md / .pdf colocados na pasta `conhecimento/` (reindexados sozinhos);
  2. "Aprenda que ..." — por voz, texto ou API;
  3. Respostas que você aprovou/editou (a FRIDAY aprende o seu jeito de vender).
Busca: SQLite FTS5 (ranking BM25), em português sem acentos.
"""
import hashlib
import re
import unicodedata
from pathlib import Path

from . import db
from .config import BASE_DIR

KB_DIR = BASE_DIR / "conhecimento"

SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS kb USING fts5(
    title, body, category UNINDEXED, source UNINDEXED, created_at UNINDEXED,
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TABLE IF NOT EXISTS kb_files(path TEXT PRIMARY KEY, sha TEXT);
"""


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)
    KB_DIR.mkdir(exist_ok=True)


def _chunks(text: str, size: int = 900) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if len(cur) + len(p) > size and cur:
            out.append(cur)
            cur = ""
        cur = (cur + "\n\n" + p).strip()
        while len(cur) > size * 1.5:
            out.append(cur[:size])
            cur = cur[size:]
    if cur:
        out.append(cur)
    return out


def add(title: str, body: str, category: str = "nota", source: str = "manual") -> int:
    n = 0
    with db.conn() as c:
        for i, ch in enumerate(_chunks(body)):
            c.execute("INSERT INTO kb(title, body, category, source, created_at) VALUES(?,?,?,?,?)",
                      (title if i == 0 else f"{title} ({i + 1})", ch, category, source, db.now()))
            n += 1
    return n


def remove_source(source: str):
    with db.conn() as c:
        c.execute("DELETE FROM kb WHERE source=?", (source,))


def _fts_query(q: str) -> str:
    q = unicodedata.normalize("NFKD", q.lower())
    q = "".join(ch for ch in q if not unicodedata.combining(ch))
    words = [w for w in re.findall(r"[a-z0-9]{3,}", q) if w not in STOP]
    return " OR ".join(f'"{w}"*' for w in words[:12])


STOP = {"que", "para", "com", "uma", "como", "por", "mais", "dos", "das", "nao", "sim", "voce", "isso", "esse",
        "essa", "qual", "quais", "quanto", "tem", "ter", "sobre", "ele", "ela", "meu", "minha", "seu", "sua",
        "friday", "pode", "quero", "the", "and"}


def search(q: str, limit: int = 5, category: str | None = None) -> list[dict]:
    fq = _fts_query(q)
    if not fq:
        return []
    sql = "SELECT rowid id, title, body, category, source, bm25(kb) score FROM kb WHERE kb MATCH ?"
    args: list = [fq]
    if category:
        sql += " AND category=?"
        args.append(category)
    sql += " ORDER BY score LIMIT ?"
    args.append(limit)
    with db.conn() as c:
        try:
            return [dict(r) for r in c.execute(sql, args)]
        except Exception:
            return []


def stats() -> dict:
    with db.conn() as c:
        rows = c.execute("SELECT category, COUNT(*) n FROM kb GROUP BY category").fetchall()
    return {r["category"]: r["n"] for r in rows}


def _read(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            return "\n\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
        except Exception:
            return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def sync_folder() -> dict:
    """Reindexa a pasta conhecimento/: arquivos novos ou alterados entram, apagados saem."""
    init()
    seen, added = set(), 0
    for p in KB_DIR.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in {".txt", ".md", ".pdf"}:
            continue
        rel = str(p.relative_to(KB_DIR))
        seen.add(rel)
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        with db.conn() as c:
            r = c.execute("SELECT sha FROM kb_files WHERE path=?", (rel,)).fetchone()
        if r and r["sha"] == sha:
            continue
        remove_source("arquivo:" + rel)
        text = _read(p)
        if text.strip():
            added += add(p.stem, text, category="arquivo", source="arquivo:" + rel)
        with db.conn() as c:
            c.execute("INSERT INTO kb_files(path, sha) VALUES(?,?) ON CONFLICT(path) DO UPDATE SET sha=excluded.sha", (rel, sha))
    with db.conn() as c:
        for r in c.execute("SELECT path FROM kb_files").fetchall():
            if r["path"] not in seen:
                c.execute("DELETE FROM kb_files WHERE path=?", (r["path"],))
                c.execute("DELETE FROM kb WHERE source=?", ("arquivo:" + r["path"],))
    return {"trechos_novos": added, "arquivos": len(seen)}


def context_for(text: str, limit: int = 4, max_chars: int = 2500) -> str:
    """Trechos relevantes para colocar no prompt da IA."""
    out, total = [], 0
    for h in search(text, limit):
        piece = f"- ({h['category']}) {h['title']}: {h['body'][:700]}"
        if total + len(piece) > max_chars:
            break
        out.append(piece)
        total += len(piece)
    return "\n".join(out)
