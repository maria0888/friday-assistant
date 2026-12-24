"""Comandos rápidos: respondidos na hora, sem chamar a IA (como no Open Ultron).

Hora, data, volume, mídia e bloquear a tela são ordens diretas e simples da senhora.
Abrir programa ou site continua passando pela confirmação.
"""
import json
import os
import platform
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
VK = {"vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD, "play": 0xB3, "next": 0xB0, "prev": 0xB1}


def _norm(t: str) -> str:
    t = t.lower().strip()
    t = re.sub(r"^\s*(hey\s+)?(friday|fraidei|fraide|fridey)\b[,.!:]?\s*", "", t)
    t = re.sub(r"^(por favor|pfv|ei)[,\s]+", "", t)
    return re.sub(r"[?!.]+$", "", t).strip()


def _key(name: str, times: int = 1):
    if platform.system() != "Windows":
        raise RuntimeError("controle de som só funciona com a FRIDAY rodando no Windows")
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(VK[name], 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK[name], 0, 2, 0)


def _apps() -> dict:
    try:
        return json.loads(os.getenv("APPS", "{}") or "{}")
    except ValueError:
        return {}


def _now():
    return datetime.now(ZoneInfo(settings.TIMEZONE))


def match(texto: str) -> dict | None:
    """Devolve {"resposta": ..., ...} se for um comando rápido; senão None (vai para a IA)."""
    t = _norm(texto)
    if not t or len(t) > 70:
        return None
    try:
        if re.fullmatch(r"(que horas? (são|sao|é|e)( agora)?|me diz as horas|horas)", t):
            n = _now()
            m = f" e {n.minute} minuto{'s' if n.minute != 1 else ''}" if n.minute else " em ponto"
            return {"resposta": f"São {n.hour} hora{'s' if n.hour != 1 else ''}{m}."}
        if re.fullmatch(r"(que dia (é|e) hoje|qual (é |e )?a data( de hoje)?|que data (é|e) hoje|hoje (é|e) que dia)", t):
            n = _now()
            return {"resposta": f"Hoje é {DIAS[n.weekday()]}, {n.day} de {MESES[n.month - 1]} de {n.year}."}
        if re.fullmatch(r"(aumenta|aumentar|sobe|subir|levanta)( o| um pouco o)? (volume|som)( um pouco)?", t):
            _key("vol_up", 5)
            return {"resposta": "Aumentei o volume.", "som": True}
        if re.fullmatch(r"(abaixa|abaixar|diminui|diminuir|baixa|baixar)( o| um pouco o)? (volume|som)( um pouco)?", t):
            _key("vol_down", 5)
            return {"resposta": "Abaixei o volume.", "som": True}
        if re.fullmatch(r"(muta|mutar|silencia|silenciar|tira o som|desmuta|desmutar|volta o som)", t):
            _key("mute")
            return {"resposta": "Pronto."}
        if re.fullmatch(r"(pausa|pausar|para a música|para a musica|continua a música|continua a musica|despausa|play|toca)", t):
            _key("play")
            return {"resposta": "Pronto."}
        if re.fullmatch(r"(próxima|proxima)( música| musica| faixa)?|pula( a música| a musica)?", t):
            _key("next")
            return {"resposta": "Próxima."}
        if re.fullmatch(r"(volta|voltar)( a)? (música|musica|faixa)( anterior)?|(música|musica) anterior", t):
            _key("prev")
            return {"resposta": "Voltei."}
        if re.fullmatch(r"bloqueia(r)? (a tela|o computador|o pc)", t):
            if platform.system() != "Windows":
                return None
            import ctypes
            ctypes.windll.user32.LockWorkStation()
            return {"resposta": "Tela bloqueada."}
        m = re.fullmatch(r"(abre|abrir|abra|inicia|iniciar)( o| a)? (.+)", t)
        if m:
            alvo = m.group(3).strip()
            apps = _apps()
            nome = next((k for k in apps if k.lower() == alvo), None)
            from app import actions
            if nome:
                r = actions.propose("abrir_programa", {"nome": nome})
            elif re.fullmatch(r"[\w.-]+\.(com|com\.br|br|org|net|io|dev|ai|app)(/\S*)?", alvo):
                r = actions.propose("abrir_site", {"url": "https://" + alvo})
            else:
                return None                      # nome desconhecido: deixa a IA entender
            return {"resposta": f"Posso {r['descricao'][0].lower() + r['descricao'][1:]}? Diga confirmo.",
                    "acoes": [{"id": r["id"], "descricao": r["descricao"]}]}
    except RuntimeError:
        return None
    return None
