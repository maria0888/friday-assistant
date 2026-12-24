# Liga a Google Agenda na FRIDAY (somente leitura) pelo "Endereco secreto no formato iCal"
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }

Write-Host "Google Agenda > Configuracoes > sua agenda > Integrar agenda > Endereco secreto no formato iCal" -ForegroundColor Cyan
$url = (Read-Host "Cole aqui o endereco secreto (Ctrl+V ou botao direito) e aperte Enter").Trim()

if ($url -notmatch '^https://calendar\.google\.com/calendar/ical/.+\.ics$') {
    Write-Host "Esse nao parece um link iCal do Google Agenda (deve comecar com https://calendar.google.com/calendar/ical/ e terminar em .ics)." -ForegroundColor Red
    exit 1
}
if ($url -match '/public/') {
    Write-Host "Atencao: esse e o endereco PUBLICO. Ele so funciona se a agenda estiver publica." -ForegroundColor Yellow
    Write-Host "O ideal e o endereco SECRETO (tem /private-... no meio)." -ForegroundColor Yellow
}

# Testa antes de gravar
try {
    $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 20
    $eventos = ([regex]::Matches($r.Content, "BEGIN:VEVENT")).Count
    Write-Host "Agenda lida com sucesso: $eventos eventos encontrados." -ForegroundColor Green
} catch {
    Write-Host "Nao consegui ler a agenda com esse link ($($_.Exception.Message))." -ForegroundColor Red
    Write-Host "Se for o endereco publico, a agenda provavelmente nao e publica. Use o endereco secreto." -ForegroundColor Yellow
    $resp = Read-Host "Gravar mesmo assim? (s/n)"
    if ($resp -ne "s") { exit 1 }
}

$utf8 = New-Object Text.UTF8Encoding $false
$caminho = Join-Path $PSScriptRoot ".env"
$linhas = [IO.File]::ReadAllLines($caminho, $utf8)
$i = [Array]::FindIndex($linhas, [Predicate[string]]{ param($l) $l -match '^AGENDA_ICS_URLS=' })
if ($i -ge 0) { $linhas[$i] = "AGENDA_ICS_URLS=$url" } else { $linhas += "AGENDA_ICS_URLS=$url" }
[IO.File]::WriteAllLines($caminho, $linhas, $utf8)
Write-Host "Pronto! Link gravado no .env. Desligue e ligue a FRIDAY de novo para ela comecar a ler a agenda." -ForegroundColor Cyan
