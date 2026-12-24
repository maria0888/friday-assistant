"""Contador da cota gratuita da Meta.

Regra (desde 01/10/2026): cada número tem 1.000 mensagens de atendimento grátis por mês;
sem cartão cadastrado, a partir da 1.001ª elas NÃO são entregues. A FRIDAY conta cada envio
feito pela API e se recusa a passar do teto (cota menos a margem de segurança).
Mensagens enviadas pela equipe no app WhatsApp Business não contam — são gratuitas.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import db
from .config import settings


def month_key(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(ZoneInfo(settings.TIMEZONE))
    return dt.strftime("%Y-%m")


def used(month: str | None = None) -> int:
    with db.conn() as c:
        r = c.execute("SELECT used FROM quota WHERE month=?", (month or month_key(),)).fetchone()
    return int(r["used"]) if r else 0


def remaining() -> int:
    return max(0, settings.monthly_cap - used())


def _days_left(dt: datetime | None = None) -> int:
    dt = dt or datetime.now(ZoneInfo(settings.TIMEZONE))
    nxt = (dt.replace(day=28) + timedelta(days=4)).replace(day=1)
    return max(1, (nxt.date() - dt.date()).days)


def used_today() -> int:
    """Envios pela API desde a meia-noite (contados na tabela messages)."""
    tz = ZoneInfo(settings.TIMEZONE)
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    with db.conn() as c:
        r = c.execute(
            "SELECT COUNT(*) n FROM messages WHERE origin='friday_api' AND ts>=?", (int(start.timestamp()),)
        ).fetchone()
    return int(r["n"])


def daily_budget() -> int:
    """Divide o que sobrou da cota pelos dias que faltam no mês, para não acabar no dia 10."""
    return (remaining() + used_today()) // _days_left()


def can_spend(n: int) -> bool:
    return n <= remaining()


def spend(n: int = 1):
    with db.conn() as c:
        c.execute(
            "INSERT INTO quota(month, used) VALUES(?, ?) ON CONFLICT(month) DO UPDATE SET used = used + excluded.used",
            (month_key(), n),
        )


def status() -> dict:
    u = used()
    return {
        "mes": month_key(),
        "usadas": u,
        "teto_friday": settings.monthly_cap,
        "gratis_meta": settings.FREE_SERVICE_MESSAGES_PER_MONTH,
        "restantes": max(0, settings.monthly_cap - u),
        "hoje": used_today(),
        "orcamento_diario": daily_budget(),
        "percentual": round(100 * u / settings.monthly_cap, 1) if settings.monthly_cap else 100.0,
    }
