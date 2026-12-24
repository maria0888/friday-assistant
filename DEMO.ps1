# Abre o painel com dados FICTICIOS (nao toca no banco real)
Set-Location $PSScriptRoot
$env:DATABASE_PATH = "data/demo.db"
.\.venv\Scripts\python.exe tools\demo.py
Start-Process "http://localhost:8001/"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
