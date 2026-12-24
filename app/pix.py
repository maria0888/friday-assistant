"""Pix "copia e cola" (BR Code estático do Banco Central), gerado localmente e sem custo.

Usa a sua chave Pix do .env (PIX_KEY, PIX_NAME, PIX_CITY). O valor e a identificação da
mensalidade já vão no código, então o cliente só cola no app do banco.
"""
import re
import unicodedata

from .config import settings


def _ascii(s: str, n: int) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9 .\-]", "", s).strip()[:n] or "NA"


def _f(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def crc16(payload: str) -> str:
    crc = 0xFFFF
    for b in payload.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def configured() -> bool:
    return bool(settings.PIX_KEY)


def copia_e_cola(valor: float | None = None, txid: str = "***", chave: str | None = None,
                 nome: str | None = None, cidade: str | None = None) -> str:
    chave = (chave or settings.PIX_KEY or "").strip()
    if not chave:
        raise ValueError("Defina PIX_KEY no .env")
    conta = _f("00", "br.gov.bcb.pix") + _f("01", chave)
    p = _f("00", "01") + _f("26", conta) + _f("52", "0000") + _f("53", "986")
    if valor:
        p += _f("54", f"{float(valor):.2f}")
    p += _f("58", "BR") + _f("59", _ascii(nome or settings.PIX_NAME or "SYNTAX", 25))
    p += _f("60", _ascii(cidade or settings.PIX_CITY or "BRASIL", 15))
    tx = re.sub(r"[^A-Za-z0-9]", "", txid or "")[:25] or "***"
    p += _f("62", _f("05", tx)) + "6304"
    return p + crc16(p)
