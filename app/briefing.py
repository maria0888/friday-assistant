"""Briefing do painel J.A.R.V.I.S.: agenda, assinaturas, pagamentos, financeiro, computador, clima e notícias.
Clima: Open-Meteo (grátis). Notícias: RSS do Google Notícias (grátis).
"""
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from . import actions, agenda, browser_bridge, finance, notify, pcmonitor, subscriptions
from .config import settings

_cache: dict = {}


def _cached(key: str, ttl: int, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        val = fn()
    except Exception:
        val = hit[1] if hit else None
    _cache[key] = (time.time(), val)
    return val


def weather() -> dict | None:
    if not (settings.WEATHER_LAT or settings.WEATHER_LON):
        return None

    def fetch():
        r = httpx.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": settings.WEATHER_LAT, "longitude": settings.WEATHER_LON,
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": settings.TIMEZONE, "forecast_days": 1}, timeout=15)
        r.raise_for_status()
        d = r.json()
        return {"cidade": settings.WEATHER_CITY, "agora": d["current"]["temperature_2m"],
                "umidade": d["current"]["relative_humidity_2m"], "vento": d["current"]["wind_speed_10m"],
                "min": d["daily"]["temperature_2m_min"][0], "max": d["daily"]["temperature_2m_max"][0],
                "chuva": d["daily"]["precipitation_probability_max"][0]}
    return _cached("weather", 1800, fetch)


def news() -> list[dict]:
    def fetch():
        out = []
        for topic in [t.strip() for t in settings.NEWS_TOPICS.split(",") if t.strip()][:4]:
            url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
                {"q": topic + " when:1d", "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"})
            r = httpx.get(url, timeout=15, follow_redirects=True)
            for it in ET.fromstring(r.content).findall(".//item")[:2]:
                out.append({"tema": topic, "titulo": it.findtext("title"), "link": it.findtext("link")})
        return out
    return _cached("news", 3600, fetch) or []


def pl(n, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def money(v) -> str:
    return f"{v:,.0f}".replace(",", ".") + " reais"


def greeting() -> str:
    h = datetime.now(ZoneInfo(settings.TIMEZONE)).hour
    return "Bom dia" if h < 12 else ("Boa tarde" if h < 18 else "Boa noite")


def speech(d: dict) -> list[str]:
    lines = [f"{greeting()}, {settings.OWNER_NAME}."]
    w = d["clima"]
    if w:
        lines.append(f"Em {w['cidade'] or 'sua cidade'}, agora faz {round(w['agora'])} graus, com máxima de {round(w['max'])} "
                     f"e {w['chuva']}% de chance de chuva.")
    ag = [e for e in d["agenda"] if e.get("origem") != "assinatura"]
    if ag:
        prox = ag[0]
        lines.append(f"Na agenda de hoje: {pl(len(ag), 'compromisso', 'compromissos')}. O primeiro é {prox['titulo']} às {prox['inicio'][11:16]}.")
    else:
        lines.append("Sua agenda de hoje está livre.")
    a = d["assinaturas"]
    if a["ativos"]:
        caiu, aten = a["conexoes"].get("caiu", 0), a["conexoes"].get("atencao", 0)
        if caiu or aten:
            nomes = ", ".join(p["nome"] for p in a["problemas"][:3])
            partes = []
            if caiu:
                partes.append(pl(caiu, "conexão caída", "conexões caídas"))
            if aten:
                partes.append(pl(aten, "em alerta", "em alerta"))
            lines.append(f"Assinaturas: {' e '.join(partes)}, de {a['ativos']} clientes ativos. Verifique: {nomes}.")
        else:
            lines.append(f"As conexões dos {pl(a['ativos'], 'cliente', 'clientes')} estão estáveis.")
        if a["pagam_hoje"]:
            lines.append("Hoje é dia de pagamento de " + ", ".join(p["nome"] for p in a["pagam_hoje"]) + ".")
        if a["vencendo"]:
            lines.append(f"Nos próximos dias vencem: " + ", ".join(f"{p['nome']} dia {p['vencimento'][8:10]}" for p in a["vencendo"][:4]) + ".")
        if a["atrasados"]:
            lines.append(f"Em atraso: " + ", ".join(p["nome"] for p in a["atrasados"][:4]) + f", somando {money(a['valor_atrasado'])}.")
        if a["renovar"]:
            lines.append(f"{pl(a['renovar'], 'cliente pagou e ainda não teve', 'clientes pagaram e ainda não tiveram')} a conexão renovada.")
    f = d["financeiro"]
    lines.append(f"No financeiro do mês: entraram {money(f['entradas'])}, saíram {money(f['saidas'])}, saldo de {money(f['saldo'])}.")
    if f["a_pagar_7d"]:
        lines.append(f"Você tem {pl(len(f['a_pagar_7d']), 'conta', 'contas')} para pagar nos próximos 7 dias.")
    lines.append(pcmonitor.health_line(d["computador"]))
    if d["confirmacoes"]:
        lines.append(f"Há {pl(len(d['confirmacoes']), 'ação esperando', 'ações esperando')} a sua confirmação.")
    if d["noticias"]:
        lines.append("Nas notícias: " + d["noticias"][0]["titulo"].rsplit(" - ", 1)[0] + ".")
    return lines


def build() -> dict:
    d = {
        "agenda": agenda.today_list(),
        "semana": agenda.upcoming(7),
        "assinaturas": subscriptions.summary(),
        "relatorio": subscriptions.daily_report(force=False),
        "financeiro": finance.month(),
        "computador": pcmonitor.stats(),
        "avisos": notify.listar(True, 20),
        "confirmacoes": actions.pending(),
        "clima": weather(),
        "noticias": news(),
        "dono": settings.OWNER_NAME,
        "comercial": settings.COMMERCIAL_MONITOR,
        "extensao": browser_bridge.status(),
    }
    d["financeiro"].pop("ultimos", None)
    d["fala"] = speech(d)
    return d
