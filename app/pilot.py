"""Modo piloto: a FRIDAY enxerga e opera janelas do Windows (como o Open Ultron).

- Lê pelos próprios recursos de acessibilidade do Windows (UI Automation) o nome dos botões, menus e campos.
- Ler é livre. Clicar e digitar SÓ depois da confirmação da senhora (fila de confirmações).
- Nunca digita em campo de senha, cartão, CPF ou token, nem mexe na janela da própria FRIDAY.
"""
import platform
import re

BLOCK = re.compile(r"senha|password|cart[aã]o|cvv|c[oó]digo de seguran|cpf|token|\bpin\b", re.I)
KINDS = {"ButtonControl", "MenuItemControl", "HyperlinkControl", "EditControl", "CheckBoxControl", "RadioButtonControl",
         "ListItemControl", "TabItemControl", "ComboBoxControl", "TreeItemControl", "SplitButtonControl", "DocumentControl"}
TIPO = {"ButtonControl": "botão", "MenuItemControl": "menu", "HyperlinkControl": "link", "EditControl": "campo",
        "CheckBoxControl": "caixa", "RadioButtonControl": "opção", "ListItemControl": "item", "TabItemControl": "aba",
        "ComboBoxControl": "lista", "TreeItemControl": "item", "SplitButtonControl": "botão", "DocumentControl": "documento"}


def available() -> bool:
    if platform.system() != "Windows":
        return False
    try:
        import uiautomation  # noqa: F401
        return True
    except ImportError:
        return False


def _auto():
    if platform.system() != "Windows":
        raise RuntimeError("O modo piloto só funciona com a FRIDAY rodando direto no Windows.")
    try:
        import uiautomation as auto
    except ImportError:
        raise RuntimeError("Falta instalar o modo piloto: rode INSTALAR_VOZ.ps1.")
    return auto


def _is_friday(title: str) -> bool:
    t = (title or "").strip()
    return t == "FRIDAY" or t.startswith("FRIDAY - ")


def _windows(auto):
    out = []
    for w in auto.GetRootControl().GetChildren():
        try:
            name = w.Name or ""
            if name and not _is_friday(name) and w.ControlTypeName == "WindowControl" and not w.IsOffscreen:
                out.append(w)
        except Exception:
            continue
    return out


def _find_window(auto, janela: str | None):
    wins = _windows(auto)
    if not wins:
        raise RuntimeError("Não encontrei nenhuma janela aberta.")
    if not janela:
        return wins[0]                      # a janela mais à frente, tirando a FRIDAY
    j = janela.lower()
    for w in wins:
        if j in w.Name.lower():
            return w
    raise RuntimeError(f"Não encontrei uma janela com “{janela}”. Abertas: " + "; ".join(w.Name[:50] for w in wins[:8]))


def _walk(ctrl, depth=0, max_depth=14):
    for c in ctrl.GetChildren():
        yield c
        if depth < max_depth:
            yield from _walk(c, depth + 1, max_depth)


def janelas() -> dict:
    auto = _auto()
    with auto.UIAutomationInitializerInThread():
        return {"janelas": [w.Name[:90] for w in _windows(auto)[:15]]}


def ler(janela: str | None = None, limite: int = 70) -> dict:
    auto = _auto()
    with auto.UIAutomationInitializerInThread():
        w = _find_window(auto, janela)
        items, seen = [], set()
        for c in _walk(w):
            try:
                kind, name = c.ControlTypeName, (c.Name or "").strip()
                if kind not in KINDS or not name or c.IsOffscreen:
                    continue
                key = (kind, name)
                if key in seen:
                    continue
                seen.add(key)
                items.append({"tipo": TIPO.get(kind, kind), "nome": name[:80]})
                if len(items) >= limite:
                    break
            except Exception:
                continue
        return {"janela": w.Name[:90], "elementos": items}


def _find_control(w, nome: str, only_edit=False):
    alvo = nome.lower().strip()
    best = None
    for c in _walk(w):
        try:
            if c.ControlTypeName not in KINDS or (only_edit and c.ControlTypeName not in ("EditControl", "ComboBoxControl", "DocumentControl")):
                continue
            n = (c.Name or "").lower().strip()
            if not n:
                continue
            if n == alvo:
                return c
            if best is None and alvo in n:
                best = c
        except Exception:
            continue
    if best is None:
        raise RuntimeError(f"Não achei “{nome}” nessa janela.")
    return best


def clicar(janela: str, elemento: str) -> str:
    if BLOCK.search(elemento or ""):
        raise PermissionError("Por segurança, não mexo em campos de senha, cartão, CPF ou token.")
    auto = _auto()
    with auto.UIAutomationInitializerInThread():
        w = _find_window(auto, janela)
        c = _find_control(w, elemento)
        if c.ControlTypeName == "EditControl" and getattr(c, "IsPassword", False):
            raise PermissionError("Esse é um campo de senha: a senhora mesma preenche.")
        w.SetActive()
        for pattern in ("GetInvokePattern", "GetTogglePattern", "GetSelectionItemPattern", "GetExpandCollapsePattern"):
            try:
                p = getattr(c, pattern)()
                if p:
                    {"GetInvokePattern": lambda: p.Invoke(), "GetTogglePattern": lambda: p.Toggle(),
                     "GetSelectionItemPattern": lambda: p.Select(), "GetExpandCollapsePattern": lambda: p.Expand()}[pattern]()
                    return f"Cliquei em “{c.Name}” na janela {w.Name[:50]}."
            except Exception:
                continue
        c.Click(simulateMove=True)
        return f"Cliquei em “{c.Name}” na janela {w.Name[:50]}."


def digitar(janela: str, campo: str, texto: str) -> str:
    if BLOCK.search(campo or ""):
        raise PermissionError("Por segurança, não preencho senha, cartão, CPF ou token.")
    auto = _auto()
    with auto.UIAutomationInitializerInThread():
        w = _find_window(auto, janela)
        c = _find_control(w, campo, only_edit=True)
        if getattr(c, "IsPassword", False):
            raise PermissionError("Esse é um campo de senha: a senhora mesma preenche.")
        w.SetActive()
        try:
            c.GetValuePattern().SetValue(texto)
        except Exception:
            c.Click(simulateMove=True)
            auto.SendKeys("{Ctrl}a", waitTime=0.05)
            auto.SendKeys(texto.replace("{", "{{}").replace("}", "{}}"), interval=0.01, waitTime=0.1)
        return f"Escrevi no campo “{c.Name}” da janela {w.Name[:50]}."
