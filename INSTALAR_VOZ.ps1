# Instala a janela de aplicativo da FRIDAY e a escuta do nome "Friday" (como a Siri)
#   - pywebview: janela propria, sem navegador
#   - vosk + modelo pequeno (40 MB): reconhece "Friday" no proprio computador, sem mandar audio para a internet
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "Rode primeiro .\INSTALAR.ps1" -ForegroundColor Yellow; exit 1 }

Write-Host "Instalando bibliotecas da janela e da voz..." -ForegroundColor Cyan
& $py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "Falhou a instalacao das bibliotecas." -ForegroundColor Red; exit 1 }

$dest = Join-Path $PSScriptRoot "modelos\vosk-en"
if (Test-Path (Join-Path $dest "am")) {
    Write-Host "Modelo de voz ja instalado." -ForegroundColor Green
} else {
    Write-Host "Baixando o modelo de voz (cerca de 40 MB)..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "modelos") | Out-Null
    $zip = Join-Path $env:TEMP "vosk-model-small-en-us-0.15.zip"
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip" -OutFile $zip
    $tmp = Join-Path $env:TEMP "friday_vosk"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
    Move-Item (Join-Path $tmp "vosk-model-small-en-us-0.15") $dest
    Remove-Item $zip -Force
    Write-Host "Modelo de voz instalado." -ForegroundColor Green
}

$spk = Join-Path $PSScriptRoot "modelos\vosk-spk"
if (Test-Path (Join-Path $spk "final.ext.raw")) {
    Write-Host "Reconhecimento da sua voz ja instalado." -ForegroundColor Green
} else {
    Write-Host "Baixando o reconhecimento da sua voz (cerca de 13 MB)..." -ForegroundColor Cyan
    $zip = Join-Path $env:TEMP "vosk-model-spk-0.4.zip"
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest -Uri "https://alphacephei.com/vosk/models/vosk-model-spk-0.4.zip" -OutFile $zip
    $tmp = Join-Path $env:TEMP "friday_spk"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    if (Test-Path $spk) { Remove-Item $spk -Recurse -Force }
    Move-Item (Join-Path $tmp "vosk-model-spk-0.4") $spk
    Remove-Item $zip -Force
    Write-Host "Reconhecimento da sua voz instalado." -ForegroundColor Green
}

Write-Host "Testando o microfone..." -ForegroundColor Cyan
& $py -c "import sounddevice as sd; d=sd.query_devices(kind='input'); print('Microfone:', d['name'])"

Write-Host ""
Write-Host "Pronto! Abra a FRIDAY e clique em 'Minha voz' para cadastrar a sua voz." -ForegroundColor Green
