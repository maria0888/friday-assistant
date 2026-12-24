#!/usr/bin/env bash
# Liga a FRIDAY no WSL2 e abre o painel no navegador do Windows.
cd "$(dirname "$0")"
VENV="$HOME/.friday/venv"
PORT=$(grep -E '^APP_PORT=' .env 2>/dev/null | cut -d= -f2 | tr -d '\r')
PORT=${PORT:-8000}
( sleep 3; cmd.exe /c start "" "http://localhost:$PORT/" >/dev/null 2>&1 ) &
exec "$VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
