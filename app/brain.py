"""Cérebro comercial da FRIDAY.

Lê a conversa de um contato e devolve: etapa do funil, temperatura, interesse, resumo,
próximo passo e (se for a vez da empresa responder) um rascunho de resposta.
Usa o Groq (plano gratuito). Sem chave ou sem limite disponível, usa regras locais.
A FRIDAY nunca inventa preço, prazo ou condição: se não souber, o rascunho pergunta ou deixa [colchetes].
"""
import json
import re
import time
import unicodedata

import httpx

from .config import settings

STAGES = ["novo", "conversa", "proposta", "negociacao", "assinado", "perdido"]
TEMPS = ["quente", "morno", "frio"]


def canon(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", t)).strip()


PRICE = ["preco", "valor", "quanto custa", "quanto fica", "quanto e", "orcamento", "parcela", "parcelado",
         "pix", "cartao", "boleto", "desconto", "tabela", "forma de pagamento", "custa"]
SIGNED = ["assinei", "ja assinei", "pronto assinei", "paguei", "comprovante", "ja paguei"]
CONTRACT = ["manda o contrato", "pode mandar o contrato", "manda o link", "link para assinar", "onde assino",
            "como assino", "recebi o contrato", "vou assinar", "assino hoje", "assino depois"]
CLOSE = ["assinado", "vou querer", "quero sim", "pode mandar", "pode fazer", "manda o link", "manda o pix",
         "paguei", "comprovante", "ja paguei", "fechar", "pode enviar", "vamos fechar", "bora"]
OBJECTION = ["caro", "muito caro", "vou pensar", "depois eu vejo", "mais pra frente", "sem dinheiro",
             "nao tenho como", "outro lugar", "concorrente", "mais barato"]
LOST = ["nao tenho interesse", "nao quero", "nao preciso", "pare de", "nao me mande", "sem interesse",
        "desisti", "ja comprei", "ja resolvi"]


def _has(text: str, terms: list[str]) -> list[str]:
    c = canon(text)
    return [t for t in terms if re.search(rf"\b{re.escape(t)}\b", c)]


def rules(contact: dict, msgs: list[dict], now: int) -> dict:
    """Análise sem IA: rápida, grátis e previsível."""
    client_txt = " ".join(m["text"] or "" for m in msgs if m["direction"] == "in")
    recent_client = " ".join(m["text"] or "" for m in msgs[-6:] if m["direction"] == "in")
    last = msgs[-1] if msgs else None
    stage = contact.get("stage") or "novo"
    temp = "morno"
    reasons = []

    if _has(recent_client, LOST):
        stage, temp = "perdido", "frio"
        reasons.append("cliente disse que não tem interesse")
    elif _has(recent_client, SIGNED):
        stage, temp = "assinado", "quente"
        reasons.append("cliente disse que assinou/pagou — confirme antes de comemorar")
    elif _has(recent_client, CONTRACT) or stage == "contrato_enviado":
        stage, temp = "contrato_enviado", "quente"
        reasons.append("contrato em andamento — falta a assinatura")
    elif _has(recent_client, CLOSE):
        stage = "negociacao"
        temp = "quente"
        reasons.append("sinais de fechamento: " + ", ".join(_has(recent_client, CLOSE)))
    elif _has(recent_client, OBJECTION):
        stage, temp = "negociacao", "morno"
        reasons.append("objeção: " + ", ".join(_has(recent_client, OBJECTION)))
    elif _has(client_txt, PRICE):
        stage = "proposta" if STAGES.index(stage) < STAGES.index("proposta") else stage
        temp = "quente"
        reasons.append("perguntou sobre preço/pagamento")
    elif any(m["direction"] == "out" for m in msgs):
        stage = "conversa" if stage == "novo" else stage

    needs_reply = bool(last and last["direction"] == "in")
    last_in = max((m["ts"] for m in msgs if m["direction"] == "in"), default=0)
    if last_in and now - last_in > settings.COOLING_HOURS * 3600 and stage not in ("assinado", "perdido"):
        temp = "frio"
        reasons.append(f"sem resposta do cliente há mais de {settings.COOLING_HOURS}h")

    draft = ""
    if needs_reply:
        if stage == "assinado":
            draft = "Recebido! Muito obrigado pela confiança 🙏 Já vou dar andamento e te mantenho informado por aqui."
        elif stage == "perdido":
            draft = "Tudo bem, obrigado pelo retorno! Se mudar de ideia ou precisar de algo, é só me chamar 😊"
        elif any(r.startswith("objeção") for r in reasons):
            draft = ("Entendo totalmente! Posso te mostrar rapidinho como isso se paga? [ARGUMENTO/CONDIÇÃO] "
                     "Se fizer sentido, deixo tudo pronto pra você hoje.")
        elif "perguntou sobre preço/pagamento" in reasons:
            draft = "Claro! O valor é [VALOR]. Posso te explicar como funciona e as formas de pagamento?"
        elif stage == "contrato_enviado":
            draft = "Qualquer dúvida no contrato é só me chamar! Consegue assinar hoje? Leva 2 minutinhos pelo celular 😊"
        elif stage == "negociacao" and temp == "quente":
            draft = "Perfeito! Vou te passar os próximos passos agora mesmo. [CONFIRME OS DADOS]"
        elif stage == "novo":
            draft = "Olá! Tudo bem? Obrigado pelo contato 😊 Me conta um pouquinho do que você procura para eu te ajudar melhor?"
        else:
            draft = "[Responda à última pergunta do cliente]"

    return {
        "stage": stage, "temperature": temp,
        "interest": contact.get("interest") or "",
        "summary": (client_txt[-220:] if client_txt else "Sem mensagens do cliente ainda."),
        "next_action": "Responder o cliente" if needs_reply else ("Fazer follow-up" if temp == "frio" else "Aguardar cliente"),
        "needs_reply": needs_reply, "reply_draft": draft,
        "value": None,
        # Contrato enviado e não assinado esfria rápido: lembrete em 3h.
        "followup_hours": 3 if stage == "contrato_enviado" else (24 if temp != "frio" else 48),
        "reason": "; ".join(reasons) or "conversa em andamento", "engine": "regras",
    }


PROMPT = """Você é a FRIDAY, copiloto comercial de um negócio que fecha contratos pelo WhatsApp.
Sobre o negócio: {business}
Tom das respostas: {tone}

Analise a conversa abaixo (cliente = lead; empresa = nós) e responda SOMENTE um JSON com:
{{"stage": um de {stages},
 "temperature": um de {temps},
 "interest": "o que o cliente quer, em poucas palavras",
 "value": número em reais se o valor da venda aparecer na conversa, senão null,
 "summary": "resumo de 1-2 frases do ponto em que a negociação está",
 "next_action": "próximo passo concreto para fechar",
 "needs_reply": true se a última mensagem relevante é do cliente e ainda não foi respondida,
 "reply_draft": "se needs_reply, a resposta ideal pronta para colar no WhatsApp; senão um follow-up curto se o lead esfriou; senão \\"\\"",
 "followup_hours": em quantas horas fazer follow-up se o cliente não responder,
 "lost_reason": "se perdido: motivo em poucas palavras (preço, sem documento, concorrente, sumiu...), senão null",
 "reason": "por que você classificou assim"}}
Objetivo principal: levar o lead até o CONTRATO ASSINADO. Use "contrato_enviado" quando o contrato/link de assinatura já foi mandado e falta assinar; "assinado" só quando a assinatura for confirmada.
Regras: nunca invente preço, prazo, estoque ou condição que não esteja na conversa ou na descrição do negócio — use [COLCHETES] para o dono preencher. Respostas curtas, humanas, em português do Brasil, no máximo 3 frases. Não use pressão agressiva.

Conhecimento do negócio (fonte da verdade para preços, condições e regras; e exemplos de respostas aprovadas pelo dono):
{knowledge}

Etapa atual registrada: {stage}
Conversa (mais antiga primeiro):
{conversation}"""


def _fmt(msgs: list[dict]) -> str:
    lines = []
    for m in msgs[-25:]:
        who = "CLIENTE" if m["direction"] == "in" else "EMPRESA"
        when = time.strftime("%d/%m %H:%M", time.localtime(m["ts"] or 0))
        lines.append(f"[{when}] {who}: {(m['text'] or '')[:500]}")
    return "\n".join(lines)


def _knowledge(msgs: list[dict]) -> str:
    from . import knowledge
    recent = " ".join(m["text"] or "" for m in msgs[-6:] if m["direction"] == "in")
    try:
        return knowledge.context_for(recent) or "(base vazia)"
    except Exception:
        return "(base indisponível)"


def _groq(model: str, prompt: str) -> dict:
    r = httpx.post(
        f"{settings.GROQ_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
        json={"model": model, "temperature": 0.2, "response_format": {"type": "json_object"},
              "messages": [{"role": "user", "content": prompt}]},
        timeout=40,
    )
    r.raise_for_status()
    return json.loads(r.json()["choices"][0]["message"]["content"])


def analyze(contact: dict, msgs: list[dict], now: int | None = None, use_ai: bool = True) -> dict:
    now = now or int(time.time())
    base = rules(contact, msgs, now)
    if not use_ai or not settings.GROQ_API_KEY or not msgs:
        return base
    prompt = PROMPT.format(
        business=settings.BUSINESS_DESCRIPTION or "(não informado)", tone=settings.SALES_TONE,
        stages=STAGES, temps=TEMPS, stage=contact.get("stage") or "novo", conversation=_fmt(msgs),
        knowledge=_knowledge(msgs),
    )
    for model in (settings.GROQ_MODEL, settings.GROQ_FALLBACK_MODEL):
        try:
            out = _groq(model, prompt)
            break
        except Exception:
            out = None
    if not out:
        return base
    result = {**base, **{k: v for k, v in out.items() if v is not None or k == "value"}}
    if result.get("stage") not in STAGES:
        result["stage"] = base["stage"]
    if result.get("temperature") not in TEMPS:
        result["temperature"] = base["temperature"]
    # O fato "quem falou por último" vem do banco, não da IA.
    result["needs_reply"] = base["needs_reply"]
    result["engine"] = "groq"
    return result


def transcribe(path: str) -> str | None:
    """Transcreve áudio do cliente com o Whisper do Groq (gratuito)."""
    if not settings.GROQ_API_KEY or not path:
        return None
    try:
        with open(path, "rb") as fh:
            r = httpx.post(
                f"{settings.GROQ_BASE_URL}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                data={"model": settings.GROQ_TRANSCRIBE_MODEL, "language": "pt"},
                files={"file": (path.rsplit("/", 1)[-1], fh)}, timeout=120,
            )
        r.raise_for_status()
        return r.json().get("text")
    except Exception:
        return None
