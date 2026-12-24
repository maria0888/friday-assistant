# Liga a FRIDAY V5 (com a janela do PowerShell aberta) e abre o painel como aplicativo
Set-Location $PSScriptRoot
if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "A FRIDAY ainda nao foi instalada. Rode primeiro: .\INSTALAR.ps1" -ForegroundColor Yellow
    exit 1
}
$port = (Select-String -Path .env -Pattern '^APP_PORT=(\d+)' -ErrorAction SilentlyContinue).Matches.Groups[1].Value
if (-not $port) { $port = 8000 }
$url = "http://127.0.0.1:$port/"
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
Start-Job -ScriptBlock { param($c, $u) Start-Sleep 3; if ($c) { & $c "--app=$u" "--window-size=1440,900" } else { Start-Process $u } } -ArgumentList $chrome, $url | Out-Null
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port $port
