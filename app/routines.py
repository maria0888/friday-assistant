"""Rotinas automáticas (rodam em segundo plano a cada ~20 s). Só leem e avisam; não executam ações."""
from . import db


def _safe(name, fn):
    try:
        fn()
    except Exception as e:
        db.audit("erro_" + name, str(e)[:300])


def tick(n: int):
    from . import agenda, finance, knowledge, pcmonitor, subscriptions
    if n % 3 == 0:          # ~1 min
        _safe("agenda", agenda.reminders)
    if n % 15 == 1:         # ~5 min
        _safe("pc", pcmonitor.alerts)
        _safe("conhecimento", knowledge.sync_folder)
    if n % 30 == 1:         # ~10 min
        _safe("assinaturas", subscriptions.tick)
        _safe("financeiro", finance.alerts)
    if n % 45 == 1:         # ~15 min
        _safe("ics", agenda.sync_ics)
