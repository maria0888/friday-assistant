"""Leitura (somente leitura) da sua conta Cloudflare: Workers e Pages do Embedded Signup.

Precisa de um API Token com permissões de LEITURA: "Workers Scripts: Read",
"Cloudflare Pages: Read" e "Account Analytics: Read". Plano gratuito da Cloudflare atende.
"""
from datetime import datetime, timedelta, timezone

import httpx

from .config import settings

API = "https://api.cloudflare.com/client/v4"


def configured() -> bool:
    return bool(settings.CLOUDFLARE_API_TOKEN and settings.CLOUDFLARE_ACCOUNT_ID)


def _h() -> dict:
    return {"Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}"}


def d1_configured() -> bool:
    return configured() and bool(settings.CLOUDFLARE_D1_DATABASE_ID)


def d1_query(sql: str, params: list | None = None) -> list[dict]:
    """Consulta SOMENTE LEITURA no D1 do Worker de signup (token precisa de 'D1: Read')."""
    if not sql.lstrip().upper().startswith("SELECT"):
        raise ValueError("A FRIDAY só faz SELECT no D1.")
    r = httpx.post(f"{API}/accounts/{settings.CLOUDFLARE_ACCOUNT_ID}/d1/database/{settings.CLOUDFLARE_D1_DATABASE_ID}/query",
                   headers=_h(), json={"sql": sql, "params": params or []}, timeout=30)
    r.raise_for_status()
    data = r.json()
    if not data.get("success"):
        raise RuntimeError(str(data.get("errors"))[:200])
    res = data.get("result") or []
    return res[0].get("results", []) if res else []


# --- leitura das conexões do Worker de Embedded Signup (nunca lê token nem conteúdo de mensagens) ---

def signup_connections() -> list[dict]:
    return d1_query("""SELECT waba_id, phone_number_id, business_id, status, last_error, token_expires_at, updated_at
                       FROM signup_sessions WHERE waba_id IS NOT NULL
                       ORDER BY updated_at DESC LIMIT 300""")


def signup_status(waba_id: str) -> dict:
    sess = d1_query("""SELECT status, phone_number_id, last_error, token_expires_at, updated_at
                       FROM signup_sessions WHERE waba_id = ? ORDER BY updated_at DESC LIMIT 1""", [waba_id])
    out = {"sessao": sess[0] if sess else None}
    try:
        ev = d1_query("""SELECT MAX(received_at) ultimo, COUNT(*) total FROM meta_webhook_events
                         WHERE waba_id = ? AND received_at >= datetime('now','-14 days')""", [waba_id])
        out["ultimo_evento"] = ev[0]["ultimo"] if ev else None
        out["eventos_14d"] = ev[0]["total"] if ev else 0
        au = d1_query("""SELECT payload, received_at FROM meta_webhook_events
                         WHERE waba_id = ? AND event_type = 'account_update' ORDER BY received_at DESC LIMIT 1""", [waba_id])
        if au:
            import json as _j
            try:
                ev_name = (_j.loads(au[0]["payload"]) or {}).get("event")
            except Exception:
                ev_name = None
            out["ultimo_account_update"] = {"evento": ev_name, "quando": au[0]["received_at"]}
    except Exception as e:
        out["erro_eventos"] = str(e)[:150]
    return out


def list_workers() -> list[str]:
    r = httpx.get(f"{API}/accounts/{settings.CLOUDFLARE_ACCOUNT_ID}/workers/scripts", headers=_h(), timeout=20)
    r.raise_for_status()
    return [w.get("id") for w in r.json().get("result", [])]


def list_pages() -> list[str]:
    r = httpx.get(f"{API}/accounts/{settings.CLOUDFLARE_ACCOUNT_ID}/pages/projects", headers=_h(), timeout=20)
    r.raise_for_status()
    return [p.get("name") for p in r.json().get("result", [])]


def worker_stats(script: str, hours: int = 24) -> dict:
    """Requisições e erros do Worker nas últimas horas (GraphQL Analytics)."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    q = """query($a: string!, $s: string!, $from: Time!, $to: Time!) {
      viewer { accounts(filter: {accountTag: $a}) {
        workersInvocationsAdaptive(limit: 1000, filter: {scriptName: $s, datetime_geq: $from, datetime_leq: $to}) {
          sum { requests errors subrequests }
        } } } }"""
    r = httpx.post(f"{API}/graphql", headers=_h(), timeout=30, json={"query": q, "variables": {
        "a": settings.CLOUDFLARE_ACCOUNT_ID, "s": script,
        "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "to": end.strftime("%Y-%m-%dT%H:%M:%SZ")}})
    r.raise_for_status()
    data = r.json()
    if data.get("errors"):
        raise RuntimeError(str(data["errors"])[:200])
    rows = data["data"]["viewer"]["accounts"][0]["workersInvocationsAdaptive"]
    req = sum(x["sum"]["requests"] for x in rows)
    err = sum(x["sum"]["errors"] for x in rows)
    return {"requisicoes": req, "erros": err, "taxa_erro": round(100 * err / req, 1) if req else 0.0, "horas": hours}


def pages_latest(project: str) -> dict:
    r = httpx.get(f"{API}/accounts/{settings.CLOUDFLARE_ACCOUNT_ID}/pages/projects/{project}/deployments",
                  headers=_h(), params={"per_page": 1}, timeout=20)
    r.raise_for_status()
    res = r.json().get("result") or []
    if not res:
        return {"status": "sem_deploy"}
    d = res[0]
    stage = d.get("latest_stage") or {}
    return {"status": stage.get("status"), "etapa": stage.get("name"), "url": d.get("url"),
            "criado": d.get("created_on"), "ambiente": d.get("environment")}


def http_check(url: str) -> dict:
    """Abre a página do cliente como um visitante e mede o tempo."""
    try:
        t = datetime.now()
        r = httpx.get(url, timeout=15, follow_redirects=True, headers={"User-Agent": "FRIDAY-monitor/5"})
        ms = int((datetime.now() - t).total_seconds() * 1000)
        return {"ok": r.status_code < 400, "status": r.status_code, "ms": ms}
    except Exception as e:
        return {"ok": False, "status": None, "erro": str(e)[:150]}
