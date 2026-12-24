"""Monitor do computador: CPU, memória, disco, bateria, rede e programas mais pesados.
Só leitura. Encerrar um programa ou limpar algo seria uma AÇÃO e passaria pela confirmação.
"""
import platform
import time

import psutil

from . import notify
from .config import settings

_last_net = None


def _from_windows(w: dict) -> dict:
    """Converte o retorno do PowerShell (WSL) no mesmo formato de stats()."""
    from datetime import datetime
    disks = []
    for d in w.get("discos") or []:
        tot, free = float(d.get("total") or 0), float(d.get("livre") or 0)
        if tot:
            disks.append({"unidade": d.get("unidade"), "usado_pct": round(100 * (tot - free) / tot, 1),
                          "livre_gb": round(free / 1e9, 1), "total_gb": round(tot / 1e9, 1)})
    tot, free = float(w.get("ram_total") or 0), float(w.get("ram_livre") or 0)
    try:
        boot = datetime.fromisoformat(str(w.get("boot"))[:26]).timestamp()
        up = round((time.time() - boot) / 3600, 1)
    except ValueError:
        up = None
    bat = w.get("bateria")
    return {
        "sistema": f"{w.get('sistema') or 'Windows'} (lido do WSL)", "maquina": w.get("maquina"),
        "cpu_pct": float(w.get("cpu") or 0), "nucleos": psutil.cpu_count(),
        "ram_pct": round(100 * (tot - free) / tot, 1) if tot else 0, "ram_livre_gb": round(free / 1e9, 1),
        "ram_total_gb": round(tot / 1e9, 1), "discos": disks, "rede": None, "ligado_ha_h": up,
        "bateria": {"pct": bat.get("pct"), "na_tomada": bat.get("tomada")} if bat else None,
        "top_programas": [{"nome": p.get("nome"), "mem_mb": round(float(p.get("mem") or 0) / 1e6), "cpu": 0}
                          for p in (w.get("procs") or [])],
    }


_win_cache: dict = {}


def stats() -> dict:
    from . import hostos
    if hostos.is_wsl():
        hit = _win_cache.get("s")
        if hit and time.time() - hit[0] < 15:
            return hit[1]
        w = hostos.windows_stats()
        if w:
            res = _from_windows(w)
            _win_cache["s"] = (time.time(), res)
            return res
    return _linux_or_windows_stats()


def _linux_or_windows_stats() -> dict:
    global _last_net
    vm = psutil.virtual_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype or part.fstype in ("squashfs", "overlay", "tmpfs", "devtmpfs"):
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
            disks.append({"unidade": part.mountpoint, "usado_pct": u.percent,
                          "livre_gb": round(u.free / 1e9, 1), "total_gb": round(u.total / 1e9, 1)})
        except Exception:
            continue
    procs = []
    for p in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
        try:
            procs.append({"nome": p.info["name"], "mem_mb": round(p.info["memory_info"].rss / 1e6),
                          "cpu": p.info["cpu_percent"] or 0})
        except Exception:
            continue
    procs.sort(key=lambda x: x["mem_mb"], reverse=True)
    net = psutil.net_io_counters()
    now = time.time()
    rate = None
    if _last_net:
        dt = now - _last_net[0]
        rate = {"down_kbps": round((net.bytes_recv - _last_net[1]) / dt / 1024, 1),
                "up_kbps": round((net.bytes_sent - _last_net[2]) / dt / 1024, 1)}
    _last_net = (now, net.bytes_recv, net.bytes_sent)
    bat = None
    try:
        b = psutil.sensors_battery()
        if b:
            bat = {"pct": round(b.percent), "na_tomada": b.power_plugged}
    except Exception:
        pass
    return {
        "sistema": f"{platform.system()} {platform.release()}", "maquina": platform.node(),
        "cpu_pct": psutil.cpu_percent(interval=0.3), "nucleos": psutil.cpu_count(),
        "ram_pct": vm.percent, "ram_livre_gb": round(vm.available / 1e9, 1), "ram_total_gb": round(vm.total / 1e9, 1),
        "discos": disks, "bateria": bat, "rede": rate,
        "ligado_ha_h": round((now - psutil.boot_time()) / 3600, 1),
        "top_programas": procs[:8],
    }


def alerts():
    s = stats()
    day = time.strftime("%Y-%m-%d")
    for d in s["discos"]:
        if d["usado_pct"] >= settings.PC_DISK_ALERT:
            notify.notify(f"Disco {d['unidade']} com {d['usado_pct']}% usado (livres {d['livre_gb']} GB).",
                          "atencao", "computador", chave=f"disco:{d['unidade']}:{day}")
    if s["ram_pct"] >= settings.PC_RAM_ALERT:
        top = ", ".join(p["nome"] for p in s["top_programas"][:3])
        notify.notify(f"Memória do PC em {s['ram_pct']}%. Mais pesados: {top}.", "atencao", "computador",
                      chave=f"ram:{time.strftime('%Y-%m-%d %H')}")
    if s["bateria"] and not s["bateria"]["na_tomada"] and s["bateria"]["pct"] <= 15:
        notify.notify(f"Bateria em {s['bateria']['pct']}%. Ligue na tomada.", "urgente", "computador",
                      chave=f"bat:{time.strftime('%Y-%m-%d %H')}")
    return s


def health_line(s: dict) -> str:
    worst = max((d["usado_pct"] for d in s["discos"]), default=0)
    if worst >= settings.PC_DISK_ALERT or s["ram_pct"] >= settings.PC_RAM_ALERT:
        return (f"Seu computador precisa de atenção: memória em {round(s['ram_pct'])}% e disco mais cheio em {round(worst)}%.")
    return f"Computador saudável: processador em {round(s['cpu_pct'])}%, memória em {round(s['ram_pct'])}%."
