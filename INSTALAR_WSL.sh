#!/usr/bin/env bash
# Instala a FRIDAY V5 dentro do WSL2 (rode no terminal do WSL ou do VS Code: bash INSTALAR_WSL.sh)
set -e
cd "$(dirname "$0")"
VENV="$HOME/.friday/venv"   # o ambiente fica no Linux: em /mnt/c ele fica lento e quebra links
if ! python3 -c "import ensurepip" >/dev/null 2>&1; then
  echo "Falta o venv do Python. Rode:  sudo apt update && sudo apt install -y python3-venv python3-pip"
  exit 1
fi
mkdir -p "$HOME/.friday"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip -q
"$VENV/bin/pip" install -r requirements.txt -q
[ -f .env ] || { cp .env.example .env; echo "Criei o .env: abra e preencha (ADMIN_SECRET e EXTENSION_KEY no mínimo)."; }
"$VENV/bin/python" -m pytest -q -p no:cacheprovider
echo "FRIDAY instalada no WSL. Para ligar:  bash RODAR_WSL.sh"
