// FRIDAY — extensão do Chrome.
// Conecta SOMENTE ao servidor local da FRIDAY (127.0.0.1) e executa os comandos que ela manda.
// Ler abas é livre; abrir/fechar/clicar/preencher só chegam aqui depois que você confirma na FRIDAY.

const DEFAULT_BLOCK = [
  "bank", "banco", "itau.com", "bradesco", "santander", "caixa.gov", "bb.com.br", "nubank",
  "inter.co", "sicoob", "sicredi", "c6bank", "mercadopago", "paypal", "binance", "gov.br",
  "accounts.google.com", "login.microsoftonline.com"
];
const MAX_TEXT = 15000;

let ws = null;
let pingTimer = null;

async function settings() {
  const s = await chrome.storage.local.get(["port", "key", "block"]);
  return {
    port: Number(s.port) || 8000,
    key: s.key || "",
    block: Array.isArray(s.block) ? s.block : DEFAULT_BLOCK
  };
}

function setError(msg) { chrome.storage.local.set({ ultimoErro: msg || "" }); }

function setBadge(on) {
  chrome.action.setBadgeText({ text: on ? "ON" : "OFF" });
  chrome.action.setBadgeBackgroundColor({ color: on ? "#1f9d55" : "#9b2c2c" });
  chrome.storage.local.set({ conectado: on });
}

async function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  const s = await settings();
  if (!s.key) { setBadge(false); setError("Falta colar a chave (EXTENSION_KEY)."); return; }
  try {
    ws = new WebSocket(`ws://127.0.0.1:${s.port}/ws/extensao`);
  } catch (e) {
    setBadge(false);
    return;
  }
  let opened = false;
  ws.onopen = () => {
    opened = true;
    ws.send(JSON.stringify({ key: s.key, navegador: "Chrome", versao: chrome.runtime.getManifest().version }));
    clearInterval(pingTimer);
    // Mensagens a cada 20 s mantêm o service worker do Chrome acordado.
    pingTimer = setInterval(() => {
      if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ tipo: "ping" }));
    }, 20000);
  };
  ws.onmessage = async (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.tipo === "ok") { setBadge(true); setError(""); return; }
    if (msg.tipo === "erro") { setBadge(false); setError("A FRIDAY recusou a chave: confira se é a mesma EXTENSION_KEY do .env."); return; }
    if (msg.tipo !== "comando") return;
    let reply;
    try {
      reply = { id: msg.id, ok: true, resultado: await run(msg.comando, msg.args || {}) };
    } catch (e) {
      reply = { id: msg.id, ok: false, erro: String(e && e.message || e).slice(0, 300) };
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(reply));
  };
  ws.onclose = (ev) => {
    setBadge(false); clearInterval(pingTimer); ws = null;
    if (ev.code === 4401) setError("A FRIDAY recusou a chave: confira se é a mesma EXTENSION_KEY do .env.");
    else if (ev.code === 4403) setError("A FRIDAY recusou a conexão por não parecer vir do próprio computador.");
    else if (!opened) setError(`Não alcancei a FRIDAY em 127.0.0.1:${s.port}. Ela está ligada? A porta está certa?`);
  };
  ws.onerror = () => { setBadge(false); };
}

function hostOf(url) {
  try { return new URL(url).hostname.toLowerCase(); } catch { return ""; }
}

async function assertAllowed(tab) {
  const s = await settings();
  const url = (tab.url || "").toLowerCase();
  if (!/^https?:/.test(url)) throw new Error("Não posso acessar páginas internas do navegador.");
  const host = hostOf(url);
  const hit = s.block.find(p => p && host.includes(p.toLowerCase()));
  if (hit) throw new Error(`Site protegido (${host}). Por segurança, não leio nem mexo nele.`);
}

async function getTab(id) {
  const tab = await chrome.tabs.get(Number(id));
  await assertAllowed(tab);
  return tab;
}

async function run(cmd, a) {
  switch (cmd) {
    case "listar_abas": {
      const tabs = await chrome.tabs.query({});
      return { abas: tabs.map(t => ({ id: t.id, titulo: (t.title || "").slice(0, 120), url: (t.url || "").slice(0, 300), ativa: t.active })) };
    }
    case "ler_aba": {
      const tab = a.id ? await getTab(a.id) : (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0];
      if (!tab) throw new Error("Nenhuma aba ativa.");
      await assertAllowed(tab);
      const [r] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        args: [MAX_TEXT],
        func: (max) => {
          const label = (el) => {
            const lab = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
            const own = ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)
              ? [lab && lab.innerText, el.closest("label") && el.closest("label").innerText, el.getAttribute("aria-label"), el.placeholder, el.name]
              : [el.innerText, el.value, el.getAttribute("aria-label")];
            return (own.find(x => x && x.trim()) || "").trim().replace(/\s+/g, " ").slice(0, 80);
          };
          const els = [...document.querySelectorAll("a[href],button,[role=button],input,textarea,select")]
            .filter(el => el.offsetParent !== null && el.type !== "hidden")
            .slice(0, 80)
            .map(el => ({ tipo: el.tagName.toLowerCase() + (el.type ? ":" + el.type : ""), texto: el.type === "password" ? "(campo de senha)" : label(el) }))
            .filter(x => x.texto);
          return { titulo: document.title, url: location.href, texto: (document.body.innerText || "").slice(0, max), elementos: els };
        }
      });
      return r.result;
    }
    case "abrir_aba": {
      const url = String(a.url || "");
      if (!/^https?:\/\//i.test(url)) throw new Error("Endereço inválido.");
      const t = await chrome.tabs.create({ url, active: true });
      return { id: t.id, url };
    }
    case "focar_painel": {
      // Só a página da própria FRIDAY (127.0.0.1 / localhost na porta configurada).
      const port = Number(a.port) || (await settings()).port;
      const tabs = await chrome.tabs.query({});
      const mine = tabs.find(t => new RegExp(`^http://(127\\.0\\.0\\.1|localhost):${port}/`).test(t.url || ""));
      if (mine) {
        await chrome.tabs.update(mine.id, { active: true });
        await chrome.windows.update(mine.windowId, { focused: true, drawAttention: true });
        return { id: mine.id };
      }
      const t = await chrome.tabs.create({ url: `http://127.0.0.1:${port}/`, active: true });
      await chrome.windows.update(t.windowId, { focused: true });
      return { id: t.id, aberta: true };
    }
    case "fechar_aba": {
      await chrome.tabs.remove(Number(a.id));
      return { fechada: Number(a.id) };
    }
    case "focar_aba": {
      const t = await chrome.tabs.update(Number(a.id), { active: true });
      await chrome.windows.update(t.windowId, { focused: true });
      return { id: t.id };
    }
    case "clicar": {
      const tab = await getTab(a.id);
      const [r] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        args: [String(a.texto || "")],
        func: (texto) => {
          const norm = s => (s || "").trim().replace(/\s+/g, " ").toLowerCase();
          const want = norm(texto);
          const cands = [...document.querySelectorAll("button,a[href],[role=button],input[type=submit],input[type=button],summary,label")]
            .filter(el => el.offsetParent !== null);
          const txt = el => norm(el.innerText || el.value || el.getAttribute("aria-label"));
          const el = cands.find(e => txt(e) === want) || cands.find(e => txt(e).includes(want));
          if (!el) return { ok: false, erro: `Não achei nada clicável com o texto "${texto}".` };
          el.scrollIntoView({ block: "center" });
          el.click();
          return { ok: true, clicado: txt(el).slice(0, 80) };
        }
      });
      if (!r.result.ok) throw new Error(r.result.erro);
      return r.result;
    }
    case "preencher": {
      const tab = await getTab(a.id);
      const [r] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        args: [String(a.campo || ""), String(a.texto ?? "")],
        func: (campo, texto) => {
          const norm = s => (s || "").trim().replace(/\s+/g, " ").toLowerCase();
          const want = norm(campo);
          const fields = [...document.querySelectorAll("input,textarea,select")].filter(el => el.offsetParent !== null && el.type !== "hidden");
          const names = el => {
            const lab = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
            return [lab && lab.innerText, el.closest("label") && el.closest("label").innerText, el.getAttribute("aria-label"), el.placeholder, el.name, el.id].map(norm).filter(Boolean);
          };
          const el = fields.find(f => names(f).some(n => n === want)) || fields.find(f => names(f).some(n => n.includes(want)));
          if (!el) return { ok: false, erro: `Não achei o campo "${campo}".` };
          if (el.type === "password" || /cart(a|ã)o|card|cvv|cpf|senha|password/i.test(names(el).join(" ")))
            return { ok: false, erro: "Por segurança, não preencho senha, cartão ou CPF." };
          const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
          Object.getOwnPropertyDescriptor(proto, "value").set.call(el, texto);
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
          return { ok: true, campo: names(el)[0] || campo };
        }
      });
      if (!r.result.ok) throw new Error(r.result.erro);
      return r.result;
    }
    default:
      throw new Error("Comando desconhecido: " + cmd);
  }
}

chrome.runtime.onInstalled.addListener(() => { chrome.alarms.create("friday-reconnect", { periodInMinutes: 0.5 }); connect(); });
chrome.runtime.onStartup.addListener(() => { chrome.alarms.create("friday-reconnect", { periodInMinutes: 0.5 }); connect(); });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "friday-reconnect") connect(); });
chrome.storage.onChanged.addListener((c) => { if (c.key || c.port) { try { ws && ws.close(); } catch {} ws = null; connect(); } });
connect();
