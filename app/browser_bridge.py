"""Ponte entre a FRIDAY e a extensão do Chrome (pasta extensao_chrome/).

A extensão abre um WebSocket local (ws://127.0.0.1:PORTA/ws/extensao), se identifica com a
chave da extensão (EXTENSION_KEY no .env) e fica esperando comandos.

Comandos:
  listar_abas, ler_aba              -> leitura (o agente usa direto)
  abrir_aba, fechar_aba, focar_aba,
  clicar, preencher                 -> ações (só depois da sua confirmação, na fila de ações)
"""
import asyncio
import hmac
import itertools
import json

from fastapi import WebSocket, WebSocketDisconnect

from . import db
from .config import settings

_ws: WebSocket | None = None
_loop: asyncio.AbstractEventLoop | None = None
_pending: dict[int, asyncio.Future] = {}
_ids = itertools.count(1)
_info: dict = {}


def connected() -> bool:
    return _ws is not None


def status() -> dict:
    return {"conectada": connected(), **_info}


def _is_local(ws: WebSocket) -> bool:
    host = ws.client.host if ws.client else ""
    return host in ("127.0.0.1", "::1", "localhost") and not any(
        h in ws.headers for h in ("cf-connecting-ip", "x-forwarded-for"))


async def handle(ws: WebSocket):
    """Recebe a conexão da extensão. Só aceita do próprio computador e com a chave certa."""
    global _ws, _loop
    await ws.accept()
    if not _is_local(ws):
        db.audit("extensao_recusada", {"motivo": "conexao de fora do computador", "host": ws.client.host if ws.client else ""})
        await ws.close(code=4403)
        return
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
    except Exception:
        db.audit("extensao_recusada", {"motivo": "nao se identificou"})
        await ws.close(code=4400)
        return
    key = str(hello.get("key") or "").strip()
    if not settings.EXTENSION_KEY or not hmac.compare_digest(key, settings.EXTENSION_KEY):
        db.audit("extensao_recusada", {"motivo": "EXTENSION_KEY vazia no .env" if not settings.EXTENSION_KEY else "chave diferente",
                                       "tamanho_recebido": len(key), "tamanho_esperado": len(settings.EXTENSION_KEY)})
        await ws.send_text(json.dumps({"tipo": "erro", "erro": "chave inválida"}))
        await ws.close(code=4401)
        return
    if _ws is not None:
        try:
            await _ws.close(code=4000)
        except Exception:
            pass
    _ws, _loop = ws, asyncio.get_running_loop()
    _info.update({"navegador": str(hello.get("navegador") or "Chrome")[:60], "versao": hello.get("versao"),
                  "desde": db.now()})
    await ws.send_text(json.dumps({"tipo": "ok"}))
    db.audit("extensao_conectada", _info)
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("tipo") == "ping":
                await ws.send_text(json.dumps({"tipo": "pong"}))
                continue
            fut = _pending.pop(int(msg.get("id") or 0), None)
            if fut and not fut.done():
                fut.set_result(msg)
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        if _ws is ws:
            _ws = None
            _info.clear()
        for f in list(_pending.values()):
            if not f.done():
                f.set_exception(ConnectionError("extensão desconectou"))
        _pending.clear()


async def _call(cmd: str, args: dict, timeout: float) -> dict:
    if _ws is None:
        raise ConnectionError("A extensão da FRIDAY não está conectada no Chrome.")
    mid = next(_ids)
    fut = asyncio.get_running_loop().create_future()
    _pending[mid] = fut
    await _ws.send_text(json.dumps({"tipo": "comando", "id": mid, "comando": cmd, "args": args}))
    try:
        msg = await asyncio.wait_for(fut, timeout)
    finally:
        _pending.pop(mid, None)
    if not msg.get("ok"):
        raise RuntimeError(msg.get("erro") or "a extensão recusou o comando")
    return msg.get("resultado") or {}


def call(cmd: str, args: dict | None = None, timeout: float = 20) -> dict:
    """Chamada síncrona (usada pelo agente e pela fila de ações, que rodam em threads)."""
    if _ws is None or _loop is None:
        raise ConnectionError("A extensão da FRIDAY não está conectada no Chrome. Abra o Chrome com a extensão instalada.")
    fut = asyncio.run_coroutine_threadsafe(_call(cmd, args or {}, timeout), _loop)
    return fut.result(timeout + 2)
