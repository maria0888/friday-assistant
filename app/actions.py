"""Fila de confirmação: a FRIDAY PROPÕE, você CONFIRMA, só então ela executa.

Toda ação que muda algo (abrir programa ou site, criar compromisso, lançar no financeiro,
registrar pagamento, gravar conhecimento, escrever arquivo, rodar comando) entra aqui como
"pendente". Pedidos expiram em 30 minutos. Nada é executado sem o seu "confirmo".
"""
import json
import os
import platform
import shlex
import shutil
import subprocess
import time
import webbrowser
from pathlib import Path

from . import db
from .config import BASE_DIR, settings

EXPIRE_SECONDS = 30 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS acoes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER,
    tipo TEXT,
    descricao TEXT,
    params TEXT,
    status TEXT DEFAULT 'pendente',   -- pendente | executada | recusada | falhou | expirada
    resultado TEXT,
    decidido_em INTEGER
);
"""


def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


# ---------------- pastas permitidas ----------------

def project_roots() -> list[Path]:
    roots = []
    for raw in (settings.PROJECTS_DIRS or "").split(";"):
        raw = raw.strip().strip('"')
        if raw:
            from . import hostos
            raw = hostos.win_to_wsl(raw)
            p = Path(raw).expanduser().resolve()
            if p.is_dir():
                roots.append(p)
    return roots


def inside_projects(path: str) -> Path:
    """Garante que o caminho está dentro de uma pasta de projeto liberada."""
    p = Path(path).expanduser()
    roots = project_roots()
    if not p.is_absolute() and roots:
        p = roots[0] / p
    p = p.resolve()
    for r in roots:
        if p == r or r in p.parents:
            return p
    raise PermissionError("Caminho fora das pastas liberadas em PROJECTS_DIRS.")


# ---------------- executores ----------------

def _open_program(nome: str) -> str:
    apps = {}
    try:
        apps = json.loads(os.getenv("APPS", "{}") or "{}")
    except ValueError:
        pass
    target = next((v for k, v in apps.items() if k.lower() == nome.lower().strip()), nome)
    from . import hostos
    hostos.open_target(target)
    return f"Abri {nome}."


def _open_site(url: str) -> str:
    if not url.startswith(("http://", "https://")):
        import urllib.parse
        url = "https://www.google.com/search?q=" + urllib.parse.quote(url)
    from . import hostos
    hostos.open_target(url) if hostos.is_wsl() else webbrowser.open(url)
    return f"Abri {url}."


def _write_file(caminho: str, conteudo: str) -> str:
    p = inside_projects(caminho)
    if p.exists():
        bk = BASE_DIR / "data" / "backups" / time.strftime("%Y%m%d-%H%M%S")
        bk.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, bk / p.name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(conteudo, encoding="utf-8")
    return f"Gravei {p} ({len(conteudo)} caracteres). Cópia anterior em data/backups."


def _run_command(comando: str, pasta: str = "") -> str:
    cwd = inside_projects(pasta) if pasta else (project_roots()[0] if project_roots() else None)
    if cwd is None:
        raise PermissionError("Defina PROJECTS_DIRS no .env para rodar comandos.")
    shell = platform.system() == "Windows"  # no WSL os comandos rodam no Linux (bash)
    r = subprocess.run(comando if shell else shlex.split(comando), cwd=str(cwd), shell=shell,
                       capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
    out = (r.stdout or "")[-3000:] + ("\n[erros]\n" + r.stderr[-2000:] if r.stderr else "")
    return f"Código de saída {r.returncode}.\n{out}".strip()


def _browser(cmd):
    def run(p):
        from . import browser_bridge
        r = browser_bridge.call(cmd, p)
        return {"abrir_aba": lambda: f"Abri a aba {r.get('url')}.",
                "fechar_aba": lambda: "Aba fechada.",
                "focar_aba": lambda: "Aba trazida para a frente.",
                "clicar": lambda: f"Cliquei em “{r.get('clicado')}”.",
                "preencher": lambda: f"Preenchi o campo “{r.get('campo')}”."}[cmd]()
    return run


def _executors():
    from . import agenda, finance, knowledge, subscriptions
    return {
        "abrir_aba": _browser("abrir_aba"),
        "fechar_aba": _browser("fechar_aba"),
        "focar_aba": _browser("focar_aba"),
        "clicar": _browser("clicar"),
        "preencher": _browser("preencher"),
        "abrir_programa": lambda p: _open_program(p["nome"]),
        "abrir_site": lambda p: _open_site(p["url"]),
        "criar_evento": lambda p: f"Compromisso criado: {agenda.create(p)['titulo']}.",
        "lancar_financeiro": lambda p: f"Lançamento registrado: {finance.add(p)['descricao']}.",
        "registrar_pagamento": lambda p: f"Pagamento registrado para {subscriptions.pay_by_name(p['cliente'], p.get('valor'), p.get('metodo') or 'manual')}.",
        "aprender": lambda p: f"Aprendido ({knowledge.add(p['titulo'], p['conteudo'], category='aprendido', source='voz')} trechos).",
        "escrever_arquivo": lambda p: _write_file(p["caminho"], p["conteudo"]),
        "executar_comando": lambda p: _run_command(p["comando"], p.get("pasta", "")),
        "piloto_clicar": lambda p: __import__("app.pilot", fromlist=["x"]).clicar(p.get("janela", ""), p["elemento"]),
        "piloto_digitar": lambda p: __import__("app.pilot", fromlist=["x"]).digitar(p.get("janela", ""), p["campo"], p["texto"]),
    }


def describe(tipo: str, p: dict) -> str:
    return {
        "abrir_programa": lambda: f"Abrir o programa “{p.get('nome')}”",
        "abrir_site": lambda: f"Abrir {p.get('url')} no navegador",
        "criar_evento": lambda: f"Criar compromisso “{p.get('titulo')}” em {p.get('inicio')}",
        "lancar_financeiro": lambda: f"Lançar {p.get('tipo', 'saida')} de R$ {float(p.get('valor') or 0):.2f}: {p.get('descricao')}",
        "registrar_pagamento": lambda: f"Registrar pagamento de {p.get('cliente')}",
        "aprender": lambda: f"Gravar na base de conhecimento: “{p.get('titulo')}”",
        "escrever_arquivo": lambda: f"Escrever o arquivo {p.get('caminho')} ({len(p.get('conteudo') or '')} caracteres)",
        "abrir_aba": lambda: f"Abrir uma aba no Chrome em {p.get('url')}",
        "fechar_aba": lambda: f"Fechar a aba {p.get('id')} do Chrome" + (f" ({p.get('titulo')})" if p.get("titulo") else ""),
        "focar_aba": lambda: f"Trazer para a frente a aba {p.get('id')} do Chrome",
        "clicar": lambda: f"Clicar em “{p.get('texto')}” na aba {p.get('id')}" + (f" ({p.get('titulo')})" if p.get("titulo") else ""),
        "preencher": lambda: f"Preencher o campo “{p.get('campo')}” com “{str(p.get('texto'))[:80]}” na aba {p.get('id')}",
        "executar_comando": lambda: f"Rodar o comando: {p.get('comando')}" + (f" (em {p.get('pasta')})" if p.get("pasta") else ""),
        "piloto_clicar": lambda: f"Clicar em “{p.get('elemento')}” na janela {p.get('janela') or 'da frente'}",
        "piloto_digitar": lambda: f"Escrever “{str(p.get('texto'))[:80]}” no campo “{p.get('campo')}” da janela {p.get('janela') or 'da frente'}",
    }.get(tipo, lambda: tipo)()


# ---------------- fila ----------------

def propose(tipo: str, params: dict) -> dict:
    if tipo not in _executors():
        raise ValueError(f"ação desconhecida: {tipo}")
    desc = describe(tipo, params)
    with db.conn() as c:
        cur = c.execute("INSERT INTO acoes(ts, tipo, descricao, params) VALUES(?,?,?,?)",
                        (db.now(), tipo, desc, json.dumps(params, ensure_ascii=False)))
        aid = cur.lastrowid
    return {"id": aid, "descricao": desc, "status": "pendente"}


def pending() -> list[dict]:
    expire()
    with db.conn() as c:
        rows = c.execute("SELECT * FROM acoes WHERE status='pendente' ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["params"] = json.loads(d["params"] or "{}")
        out.append(d)
    return out


def expire():
    with db.conn() as c:
        c.execute("UPDATE acoes SET status='expirada', decidido_em=? WHERE status='pendente' AND ts < ?",
                  (db.now(), db.now() - EXPIRE_SECONDS))


def confirm(aid: int) -> dict:
    expire()
    with db.conn() as c:
        r = c.execute("SELECT * FROM acoes WHERE id=?", (aid,)).fetchone()
    if not r or r["status"] != "pendente":
        return {"ok": False, "erro": "Essa ação não está mais pendente."}
    params = json.loads(r["params"] or "{}")
    try:
        res = _executors()[r["tipo"]](params)
        status, ok = "executada", True
    except Exception as e:
        res, status, ok = f"Falhou: {e}", "falhou", False
    with db.conn() as c:
        c.execute("UPDATE acoes SET status=?, resultado=?, decidido_em=? WHERE id=?", (status, str(res)[:5000], db.now(), aid))
    db.audit("acao_" + status, {"id": aid, "tipo": r["tipo"], "descricao": r["descricao"]})
    return {"ok": ok, "resultado": res}


def reject(aid: int) -> dict:
    with db.conn() as c:
        c.execute("UPDATE acoes SET status='recusada', decidido_em=? WHERE id=? AND status='pendente'", (db.now(), aid))
    return {"ok": True}


def history(limit: int = 30) -> list[dict]:
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT id, ts, tipo, descricao, status, resultado FROM acoes ORDER BY id DESC LIMIT ?", (limit,))]
