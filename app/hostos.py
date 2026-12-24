"""Sistema onde a FRIDAY roda: Windows, Linux ou WSL2 (Linux dentro do Windows).

No WSL2 a FRIDAY roda no Linux, mas o computador "de verdade" é o Windows. Este módulo
abre programas e sites no Windows, lê CPU, memória e discos do Windows e converte
caminhos como C:\\Users\\... para /mnt/c/Users/...
"""
import json
import os
import platform
import re
import shutil
import subprocess
from functools import lru_cache


@lru_cache(maxsize=1)
def is_wsl() -> bool:
    if platform.system() != "Linux":
        return False
    if os.getenv("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in open("/proc/version").read().lower()
    except OSError:
        return False


def name() -> str:
    return "WSL2" if is_wsl() else platform.system()


def win_to_wsl(path: str) -> str:
    """C:\\Users\\Usuario\\x  ->  /mnt/c/Users/Usuario/x (só no WSL)."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", path or "")
    if not (is_wsl() and m):
        return path
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


def _win_exe(exe: str) -> str | None:
    found = shutil.which(exe)
    if found:
        return found
    for base in ("/mnt/c/Windows/System32", "/mnt/c/Windows"):
        cand = os.path.join(base, exe)
        if os.path.exists(cand):
            return cand
    alt = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    return alt if exe == "powershell.exe" and os.path.exists(alt) else None


def open_target(target: str):
    """Abre um programa, arquivo ou endereço no computador do usuário."""
    system = platform.system()
    if system == "Windows":
        os.startfile(target)  # type: ignore[attr-defined]
    elif is_wsl():
        cmd = _win_exe("cmd.exe")
        if not cmd:
            raise RuntimeError("Não achei o cmd.exe do Windows a partir do WSL (interop desligado?).")
        # 'start' do Windows abre apps, arquivos e links; o "" é o título da janela.
        subprocess.Popen([cmd, "/c", "start", "", target], cwd="/mnt/c", stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    elif system == "Darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: não pisca a janela azul do PowerShell


def _is_friday_title(t: str) -> bool:
    """Só a janela do painel: título exatamente "FRIDAY" (janela-aplicativo) ou "FRIDAY - Google Chrome"/"- Edge".
    Pastas como FRIDAY_ESCRITORIO ou FRIDAY_V5 não contam."""
    t = (t or "").strip()
    return t == "FRIDAY" or (t.startswith("FRIDAY - ") and ("Chrome" in t or "Edge" in t))


def _activate_win32() -> bool:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if _is_friday_title(buf.value):
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(enum, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # truque do Alt para o Windows deixar trazer a janela para a frente
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    return True


def activate_window(title: str = "FRIDAY") -> bool:
    """Traz para a frente a janela do painel da FRIDAY, se ela estiver aberta."""
    if platform.system() == "Windows":
        try:
            return _activate_win32()
        except Exception:
            return False
    if not is_wsl():
        return False
    ps = _win_exe("powershell.exe")
    if not ps:
        return False
    script = ("$p = Get-Process | Where-Object { $_.MainWindowTitle -eq 'FRIDAY' -or "
              "($_.MainWindowTitle -like 'FRIDAY - *' -and ($_.MainWindowTitle -like '*Chrome*' -or $_.MainWindowTitle -like '*Edge*')) } | "
              "Select-Object -First 1; if ($p) { (New-Object -ComObject WScript.Shell).AppActivate($p.Id) | Out-Null; 'ok' } else { 'nao' }")
    try:
        r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                           capture_output=True, text=True, timeout=8, cwd="/mnt/c")
        return "ok" in (r.stdout or "")
    except Exception:
        return False


_PS_STATS = r"""
$os = Get-CimInstance Win32_OperatingSystem
$cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$disks = Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
  @{ unidade = $_.DeviceID; total = [double]$_.Size; livre = [double]$_.FreeSpace } }
$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
$procs = Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 8 | ForEach-Object {
  @{ nome = $_.ProcessName; mem = [double]$_.WorkingSet64 } }
@{
  maquina = $env:COMPUTERNAME; sistema = $os.Caption; cpu = $cpu;
  ram_total = [double]$os.TotalVisibleMemorySize * 1024; ram_livre = [double]$os.FreePhysicalMemory * 1024;
  boot = $os.LastBootUpTime.ToString("o"); discos = @($disks); procs = @($procs);
  bateria = if ($bat) { @{ pct = $bat.EstimatedChargeRemaining; tomada = ($bat.BatteryStatus -eq 2) } } else { $null }
} | ConvertTo-Json -Depth 4 -Compress
"""


def windows_stats() -> dict | None:
    """No WSL, lê o Windows de verdade pelo PowerShell. Devolve None se não der."""
    if not is_wsl():
        return None
    ps = _win_exe("powershell.exe")
    if not ps:
        return None
    try:
        r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _PS_STATS],
                           capture_output=True, text=True, timeout=20, cwd="/mnt/c")
        return json.loads(r.stdout.strip() or "null")
    except Exception:
        return None
