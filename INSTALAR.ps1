# Instala a FRIDAY V5 no Windows (rode uma vez, dentro da pasta FRIDAY_V5)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Procura um Python de verdade (o "python" do Windows as vezes e so um atalho para a Microsoft Store)
$candidatos = @(
    @{ exe = "py";      args = @("-3") },
    @{ exe = "python";  args = @() },
    @{ exe = "python3"; args = @() }
)
$py = $null
foreach ($c in $candidatos) {
    if (-not (Get-Command $c.exe -ErrorAction SilentlyContinue)) { continue }
    try {
        $a = $c.args + @("--version")
        $v = (& $c.exe @a 2>&1 | Out-String)
        if ($v -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 10) { $py = $c; break }
    } catch {}
}
if (-not $py) {
    # Python instalado mas fora do PATH: procura nas pastas padrao do Windows
    $pastas = @(
        "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
        "$env:ProgramFiles\Python3*\python.exe",
        "${env:ProgramFiles(x86)}\Python3*\python.exe",
        "$env:LOCALAPPDATA\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3*\python.exe"
    )
    $achados = foreach ($p in $pastas) { Get-ChildItem -Path $p -ErrorAction SilentlyContinue }
    foreach ($f in ($achados | Sort-Object FullName -Descending)) {
        try {
            $v = (& $f.FullName --version 2>&1 | Out-String)
            if ($v -match "Python 3\.(\d+)" -and [int]$Matches[1] -ge 10) { $py = @{ exe = $f.FullName; args = @() }; break }
        } catch {}
    }
}
if (-not $py) {
    Write-Host "Python 3.10 ou mais novo nao foi encontrado. Instale com:" -ForegroundColor Yellow
    Write-Host "  winget install -e --id Python.Python.3.12" -ForegroundColor Cyan
    Write-Host "Depois FECHE e ABRA o PowerShell de novo e rode .\INSTALAR.ps1" -ForegroundColor Yellow
    exit 1
}
$venvArgs = $py.args + @("-m", "venv", ".venv")
Write-Host "Usando o Python: $($py.exe) $($py.args -join ' ')" -ForegroundColor Cyan

if (-not (Test-Path ".venv")) { & $py.exe @venvArgs }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Criei o arquivo .env - abra e preencha ADMIN_SECRET e EXTENSION_KEY." -ForegroundColor Yellow
}
New-Item -ItemType Directory -Force -Path data, conhecimento | Out-Null
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
& .\INSTALAR_VOZ.ps1
Write-Host "FRIDAY V5 instalada. Para ligar: .\RODAR.ps1" -ForegroundColor Cyan
