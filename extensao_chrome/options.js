const DEFAULT_BLOCK = ["bank","banco","itau.com","bradesco","santander","caixa.gov","bb.com.br","nubank","inter.co","sicoob","sicredi","c6bank","mercadopago","paypal","binance","gov.br","accounts.google.com","login.microsoftonline.com"];
async function load() {
  const s = await chrome.storage.local.get(["port", "key", "block", "conectado", "ultimoErro"]);
  document.getElementById("port").value = s.port || 8000;
  document.getElementById("key").value = s.key || "";
  document.getElementById("block").value = (Array.isArray(s.block) ? s.block : DEFAULT_BLOCK).join("\n");
  document.getElementById("st").textContent = s.conectado ? "🟢 Conectada à FRIDAY" : "🔴 Desconectada" + (s.ultimoErro ? " — " + s.ultimoErro : "");
  document.getElementById("keyinfo").textContent = s.key ? `chave salva (${s.key.length} caracteres)` : "nenhuma chave salva ainda";
}
document.getElementById("save").onclick = async () => {
  const block = document.getElementById("block").value.split("\n").map(x => x.trim()).filter(Boolean);
  await chrome.storage.local.set({ port: Number(document.getElementById("port").value) || 8000, key: document.getElementById("key").value.trim(), block });
  document.getElementById("st").textContent = "Conectando…";
  setTimeout(load, 2500);
};
chrome.storage.onChanged.addListener(load);
load();
