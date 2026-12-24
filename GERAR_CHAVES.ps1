# Gera ADMIN_SECRET e EXTENSION_KEY aleatorias e grava no .env (so preenche as que estiverem vazias)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }

function Novo-Segredo {
    $b = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return ([Convert]::ToBase64String($b)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

$utf8 = New-Object Text.UTF8Encoding $false
$caminho = Join-Path $PSScriptRoot ".env"
$linhas = [IO.File]::ReadAllLines($caminho, $utf8)
$geradas = @{}
foreach ($nome in @("ADMIN_SECRET", "EXTENSION_KEY")) {
    $i = [Array]::FindIndex($linhas, [Predicate[string]]{ param($l) $l -match "^$nome=" })
    if ($i -ge 0) {
        if ($linhas[$i] -match "^$nome=\s*$") { $v = Novo-Segredo; $linhas[$i] = "$nome=$v"; $geradas[$nome] = $v }
        else { Write-Host "$nome ja estava preenchida - mantive a atual." -ForegroundColor Yellow }
    } else {
        $v = Novo-Segredo; $linhas += "$nome=$v"; $geradas[$nome] = $v
    }
}
[IO.File]::WriteAllLines($caminho, $linhas, $utf8)

if ($geradas.Count -eq 0) { Write-Host "Nada a gerar." ; exit 0 }
Write-Host "Chaves gravadas no .env" -ForegroundColor Cyan
if ($geradas.ContainsKey("ADMIN_SECRET")) {
    Write-Host "ADMIN_SECRET (senha do painel):  $($geradas['ADMIN_SECRET'])"
}
if ($geradas.ContainsKey("EXTENSION_KEY")) {
    Set-Clipboard -Value $geradas["EXTENSION_KEY"]
    Write-Host "EXTENSION_KEY (cole nas opcoes da extensao do Chrome):  $($geradas['EXTENSION_KEY'])"
    Write-Host "A EXTENSION_KEY ja foi copiada - e so colar (Ctrl+V) na extensao." -ForegroundColor Green
}
Write-Host "Guarde a ADMIN_SECRET: o painel pede ela na primeira vez." -ForegroundColor Yellow
