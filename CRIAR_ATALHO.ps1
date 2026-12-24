# Cria os atalhos da FRIDAY na Area de Trabalho (e, se quiser, para iniciar junto com o Windows)
#   .\CRIAR_ATALHO.ps1              -> atalhos "FRIDAY" e "Desligar FRIDAY" na Area de Trabalho
#   .\CRIAR_ATALHO.ps1 -ComWindows  -> tambem liga a FRIDAY sozinha quando o Windows iniciar
param([switch]$ComWindows)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$pyw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { Write-Host "Rode primeiro .\INSTALAR.ps1" -ForegroundColor Yellow; exit 1 }
$icone = Join-Path $PSScriptRoot "friday.ico"
$shell = New-Object -ComObject WScript.Shell

function Novo-Atalho($pasta, $nome, $script, $descricao, $extra = "") {
    $lnk = $shell.CreateShortcut((Join-Path $pasta "$nome.lnk"))
    $lnk.TargetPath = $pyw
    $lnk.Arguments = ('"' + (Join-Path $PSScriptRoot $script) + '" ' + $extra).Trim()
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.IconLocation = "$icone,0"
    $lnk.Description = $descricao
    $lnk.Save()
}

$desktop = [Environment]::GetFolderPath("Desktop")
Novo-Atalho $desktop "FRIDAY" "FRIDAY.pyw" "Abrir a FRIDAY"
Novo-Atalho $desktop "Desligar FRIDAY" "DESLIGAR.pyw" "Desligar a FRIDAY"
Write-Host "Atalhos criados na Area de Trabalho: FRIDAY e Desligar FRIDAY" -ForegroundColor Cyan

if ($ComWindows) {
    $startup = [Environment]::GetFolderPath("Startup")
    Novo-Atalho $startup "FRIDAY" "FRIDAY.pyw" "Ligar a FRIDAY com o Windows" "--escondida"
    Write-Host "A FRIDAY vai ligar escondida quando o Windows iniciar e aparecer quando a senhora disser Friday." -ForegroundColor Cyan
}
