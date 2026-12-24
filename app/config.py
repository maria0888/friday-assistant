"""Configuração da FRIDAY V5 — tudo vem do arquivo .env."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on", "sim"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    # Geral
    APP_NAME: str = os.getenv("APP_NAME", "FRIDAY")
    PORT: int = _int("APP_PORT", 8000)
    # No WSL, se a pasta estiver no Windows (/mnt/c...), o banco vai para o Linux (~/.friday),
    # porque o SQLite trava em pastas do Windows/OneDrive acessadas pelo WSL.
    DATABASE_PATH: str = os.getenv("DATABASE_PATH", "") or (
        str(Path.home() / ".friday" / "friday.db") if str(BASE_DIR).startswith("/mnt/")
        else str(BASE_DIR / "data" / "friday.db"))
    ADMIN_SECRET: str = os.getenv("ADMIN_SECRET", "")
    TIMEZONE: str = os.getenv("TIMEZONE", "America/Sao_Paulo")
    OWNER_NAME: str = os.getenv("OWNER_NAME", "senhora")

    # Modo de operação. MONITOR = só observa e sugere; nada é enviado sem autorização.
    # DRY_RUN = mesmo autorizado, não chama a Meta (simula). Comece com true.
    DRY_RUN: bool = _bool("DRY_RUN", True)
    # Comercial pelo WhatsApp (ler conversas do número configurado). DESLIGADO por padrão.
    COMMERCIAL_MONITOR: bool = _bool("COMMERCIAL_MONITOR", False)

    # Cloudflare (Workers/Pages do domínio da Syntax onde roda o Embedded Signup)
    CLOUDFLARE_API_TOKEN: str = os.getenv("CLOUDFLARE_API_TOKEN", "")
    CLOUDFLARE_ACCOUNT_ID: str = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
    # Banco D1 do Worker de Embedded Signup (tabelas signup_sessions e meta_webhook_events)
    CLOUDFLARE_D1_DATABASE_ID: str = os.getenv("CLOUDFLARE_D1_DATABASE_ID", "")
    # Nome do Worker de signup (um só para todos os clientes)
    SIGNUP_WORKER: str = os.getenv("SIGNUP_WORKER", "")
    # Avisar quantos dias antes do pagamento
    PAYMENT_WARN_DAYS: int = _int("PAYMENT_WARN_DAYS", 3)
    # Pix direto (sem plataforma): usado na mensagem de cobrança e no "copia e cola"
    PIX_KEY: str = os.getenv("PIX_KEY", "")
    PIX_NAME: str = os.getenv("PIX_NAME", "")
    PIX_CITY: str = os.getenv("PIX_CITY", "")
    # Hora do relatório diário das assinaturas (0-23)
    DAILY_REPORT_HOUR: int = _int("DAILY_REPORT_HOUR", 8)

    # Chave que a extensão do Chrome usa para se conectar (invente uma longa)
    EXTENSION_KEY: str = os.getenv("EXTENSION_KEY", "").strip()

    # Pastas de projetos que a FRIDAY pode LER para te ajudar a programar (separe por ;)
    PROJECTS_DIRS: str = os.getenv("PROJECTS_DIRS", "")
    # Alertas do computador
    PC_DISK_ALERT: int = _int("PC_DISK_ALERT", 90)
    PC_RAM_ALERT: int = _int("PC_RAM_ALERT", 90)

    # Meta / WhatsApp Cloud API (Coexistence)
    WA_GRAPH_VERSION: str = os.getenv("WA_GRAPH_VERSION", "v23.0")
    WA_PHONE_NUMBER_ID: str = os.getenv("WA_PHONE_NUMBER_ID", "")
    WA_ACCESS_TOKEN: str = os.getenv("WA_ACCESS_TOKEN", "")
    WA_APP_SECRET: str = os.getenv("WA_APP_SECRET", "")
    WA_VERIFY_TOKEN: str = os.getenv("WA_VERIFY_TOKEN", "")
    WA_BUSINESS_NUMBER: str = os.getenv("WA_BUSINESS_NUMBER", "")
    # Token de usuário do sistema do seu app Tech Provider (acessa os números dos clientes assinantes)
    WA_PARTNER_TOKEN: str = os.getenv("WA_PARTNER_TOKEN", "")
    # Segredo para o webhook genérico de pagamentos (/webhooks/pagamento)
    PAYMENT_WEBHOOK_SECRET: str = os.getenv("PAYMENT_WEBHOOK_SECRET", "")

    # Cota gratuita: 1.000 mensagens de atendimento por mês por número (regra da Meta desde 01/10/2026).
    # A FRIDAY para ANTES do limite para nunca gerar cobrança nem mensagem não entregue.
    FREE_SERVICE_MESSAGES_PER_MONTH: int = _int("FREE_SERVICE_MESSAGES_PER_MONTH", 1000)
    QUOTA_SAFETY_MARGIN: int = _int("QUOTA_SAFETY_MARGIN", 50)

    # Cérebro (Groq tem plano gratuito). Sem chave, a FRIDAY usa só as regras locais.
    # Cérebro principal opcional (pago ou outro grátis), qualquer API no padrão OpenAI. Vazio = só Groq.
    #   OpenAI:  LLM_BASE_URL=https://api.openai.com/v1                          LLM_MODEL=gpt-5-mini
    #   Gemini:  LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai   LLM_MODEL=gemini-3.6-flash
    #   DeepSeek: LLM_BASE_URL=https://api.deepseek.com                          LLM_MODEL=deepseek-chat
    #   NVIDIA:  LLM_BASE_URL=https://integrate.api.nvidia.com/v1                LLM_MODEL=(modelo do build.nvidia.com)
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "").strip()
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
    LLM_MODEL: str = os.getenv("LLM_MODEL", "").strip()
    # Voz: só obedece à voz cadastrada da dona (depois de cadastrar em "Minha voz")
    VOICE_ID: bool = os.getenv("VOICE_ID", "true").lower() == "true"
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    GROQ_FALLBACK_MODEL: str = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
    # auto: rápido em pedidos curtos e pensa mais nos longos; ou fixe low, medium ou high
    GROQ_REASONING: str = os.getenv("GROQ_REASONING", "auto")
    # Espera o cliente parar de digitar antes de analisar (economiza o limite grátis do Groq)
    ANALYZE_AFTER_SECONDS: int = _int("ANALYZE_AFTER_SECONDS", 90)
    GROQ_TRANSCRIBE_MODEL: str = os.getenv("GROQ_TRANSCRIBE_MODEL", "whisper-large-v3-turbo")
    GROQ_BASE_URL: str = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")


    # Voz (vozes neurais gratuitas da Microsoft via edge-tts; precisa de internet)
    VOICE_NAME: str = os.getenv("VOICE_NAME", "pt-BR-FranciscaNeural")
    VOICE_RATE: str = os.getenv("VOICE_RATE", "+8%")
    VOICE_PITCH: str = os.getenv("VOICE_PITCH", "+0Hz")

    # Painel J.A.R.V.I.S.
    WEATHER_CITY: str = os.getenv("WEATHER_CITY", "")
    WEATHER_LAT: float = _float("WEATHER_LAT", 0.0)
    WEATHER_LON: float = _float("WEATHER_LON", 0.0)
    NEWS_TOPICS: str = os.getenv("NEWS_TOPICS", "tecnologia,inteligência artificial,programação,cibersegurança")

    # Sobre o seu negócio (a FRIDAY usa isso para entender e sugerir respostas)
    BUSINESS_DESCRIPTION: str = os.getenv("BUSINESS_DESCRIPTION", "Syntax: vendo para advogados e escritórios de advocacia assinaturas mensais de conexão WhatsApp Coexistence (app Business + API no mesmo número) via Embedded Signup.")
    SALES_TONE: str = os.getenv("SALES_TONE", "cordial, direto, frases curtas, sem pressão")

    # Regras de atendimento
    NO_REPLY_ALERT_MINUTES: int = _int("NO_REPLY_ALERT_MINUTES", 30)
    COOLING_HOURS: int = _int("COOLING_HOURS", 48)

    @property
    def monthly_cap(self) -> int:
        return max(0, self.FREE_SERVICE_MESSAGES_PER_MONTH - self.QUOTA_SAFETY_MARGIN)


settings = Settings()
MEDIA_IN_DIR = BASE_DIR / "data" / "recebidos"
