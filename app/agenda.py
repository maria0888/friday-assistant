"""Agenda da FRIDAY.

- Compromissos próprios (criados por você ou por voz, sempre com confirmação);
- Leitura do Google Agenda / Outlook pelo "endereço secreto no formato iCal" (grátis, somente leitura):
  configure AGENDA_ICS_URLS no .env (separe vários por ;);
- Os vencimentos das assinaturas aparecem junto, para você não esquecer.
Lembretes viram avisos no painel e são falados no briefing.
"""
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from . import db, notify
from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS agenda(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo TEXT NOT NULL,
    inicio TEXT NOT NULL,      -- AAAA-MM-DD HH:MM (horário local)
    fim TEXT,
    local TEXT,
    notas TEXT,
    lembrete_min INTEGER DEFAULT 30,
    origem TEXT DEFAULT 'friday',   -- friday | ics
    uid TEXT UNIQUE,
    concluido INTEGER DEFAULT 0,
    criado_em INTEGER
);
"""


def tz():
    return ZoneInfo(settings.TIMEZONE)


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


def _norm(dt: str) -> str:
    dt = (dt or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            d = datetime.strptime(dt[:19] if "%S" in fmt else dt[:16] if "%H" in fmt else dt[:10], fmt)
            return d.strftime("%Y-%m-%d %H:%M" if "%H" in fmt else "%Y-%m-%d 00:00")
        except ValueError:
            continue
    raise ValueError(f"data/hora inválida: {dt!r} (use AAAA-MM-DD HH:MM)")


def create(p: dict) -> dict:
    if not p.get("titulo"):
        raise ValueError("título é obrigatório")
    ini = _norm(p["inicio"])
    fim = _norm(p["fim"]) if p.get("fim") else None
    with db.conn() as c:
        eid = c.execute(
            "INSERT INTO agenda(titulo, inicio, fim, local, notas, lembrete_min, criado_em) VALUES(?,?,?,?,?,?,?)",
            (p["titulo"], ini, fim, p.get("local"), p.get("notas"), int(p.get("lembrete_min") or 30), db.now())).lastrowid
        return dict(c.execute("SELECT * FROM agenda WHERE id=?", (eid,)).fetchone())


def delete(eid: int):
    with db.conn() as c:
        c.execute("DELETE FROM agenda WHERE id=? AND origem='friday'", (eid,))


def done(eid: int):
    with db.conn() as c:
        c.execute("UPDATE agenda SET concluido=1 WHERE id=?", (eid,))


def between(start: date, end: date) -> list[dict]:
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM agenda WHERE inicio >= ? AND inicio < ? ORDER BY inicio",
            (start.isoformat(), (end + timedelta(days=1)).isoformat()))]
    try:
        from . import subscriptions
        for p in subscriptions.payments_calendar(max(0, (end - date.today()).days)):
            if start.isoformat() <= p["vencimento"] <= end.isoformat():
                rows.append({"id": None, "titulo": f"Pagamento: {p['nome']} ({subscriptions.brl(p['valor'])})",
                             "inicio": p["vencimento"] + " 09:00", "origem": "assinatura", "concluido": 0,
                             "local": None, "notas": p["status"]})
    except Exception:
        pass
    return sorted(rows, key=lambda r: r["inicio"])


def today_list() -> list[dict]:
    t = datetime.now(tz()).date()
    return between(t, t)


def upcoming(days: int = 7) -> list[dict]:
    t = datetime.now(tz()).date()
    return between(t, t + timedelta(days=days))


def reminders():
    """Avisa X minutos antes de cada compromisso (uma vez)."""
    now = datetime.now(tz()).replace(tzinfo=None)
    with db.conn() as c:
        rows = c.execute("SELECT * FROM agenda WHERE concluido=0 AND inicio >= ? AND inicio <= ?",
                         ((now - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"),
                          (now + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M"))).fetchall()
    for r in rows:
        ini = datetime.strptime(r["inicio"], "%Y-%m-%d %H:%M")
        mins = int((ini - now).total_seconds() // 60)
        if mins <= (r["lembrete_min"] or 30):
            quando = "agora" if mins <= 1 else f"em {mins} minutos"
            notify.notify(f"Compromisso {quando}: {r['titulo']}" + (f" ({r['local']})" if r["local"] else ""),
                          "atencao", "agenda", chave=f"lembrete:{r['id']}:{r['inicio']}")


# ---------------- iCal (Google Agenda / Outlook) ----------------

def _ics_dt(val: str, params: str) -> str | None:
    val = val.strip()
    try:
        if re.fullmatch(r"\d{8}", val):
            return datetime.strptime(val, "%Y%m%d").strftime("%Y-%m-%d 00:00")
        if val.endswith("Z"):
            d = datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=ZoneInfo("UTC")).astimezone(tz())
            return d.strftime("%Y-%m-%d %H:%M")
        m = re.search(r"TZID=([^;:]+)", params)
        d = datetime.strptime(val[:15], "%Y%m%dT%H%M%S")
        if m:
            d = d.replace(tzinfo=ZoneInfo(m.group(1))).astimezone(tz())
        return d.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return None


def parse_ics(text: str) -> list[dict]:
    text = re.sub(r"\r?\n[ \t]", "", text)  # desdobra linhas
    events = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        ev = {}
        for line in block.strip().splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            name, _, params = key.partition(";")
            if name == "SUMMARY":
                ev["titulo"] = val.replace("\\,", ",").replace("\\n", " ").strip()
            elif name == "DTSTART":
                ev["inicio"] = _ics_dt(val, params)
            elif name == "DTEND":
                ev["fim"] = _ics_dt(val, params)
            elif name == "LOCATION":
                ev["local"] = val.replace("\\,", ",").strip()
            elif name == "UID":
                ev["uid"] = val.strip()
            elif name == "RRULE":
                ev["recorrente"] = True
        if ev.get("inicio") and ev.get("uid"):
            events.append(ev)
    return events


def sync_ics() -> int:
    urls = [u.strip() for u in os.getenv("AGENDA_ICS_URLS", "").split(";") if u.strip()]
    if not urls:
        return 0
    n = 0
    lo = (datetime.now(tz()) - timedelta(days=7)).strftime("%Y-%m-%d")
    hi = (datetime.now(tz()) + timedelta(days=60)).strftime("%Y-%m-%d")
    for url in urls:
        try:
            r = httpx.get(url, timeout=30, follow_redirects=True)
            r.raise_for_status()
        except Exception as e:
            notify.notify(f"Não consegui ler a agenda externa: {str(e)[:120]}", "atencao", "agenda",
                          chave=f"icserro:{date.today()}")
            continue
        with db.conn() as c:
            for ev in parse_ics(r.text):
                if not (lo <= ev["inicio"][:10] <= hi):
                    continue
                c.execute("""INSERT INTO agenda(titulo, inicio, fim, local, origem, uid, criado_em) VALUES(?,?,?,?, 'ics', ?, ?)
                             ON CONFLICT(uid) DO UPDATE SET titulo=excluded.titulo, inicio=excluded.inicio,
                             fim=excluded.fim, local=excluded.local""",
                          (ev.get("titulo") or "(sem título)", ev["inicio"], ev.get("fim"), ev.get("local"), ev["uid"], db.now()))
                n += 1
    return n
