"use strict";
const $ = (id) => document.getElementById(id);
const state = { job: null, cfg: null, map: null, routes: [], okCount: 0, result: null, texts: [], sent: [], printed: [], reprint: [], round: 0, timers: {}, fromPrefs: false };
const NS = "http://www.w3.org/2000/svg";
const PREF_KEY = "distribuidor.prefs.v1";
const JOB_KEY = "distribuidor.job.v1";   // só o id do processamento, para sobreviver a um recarregamento da página

// ------------------------------------------------------------------ utilidades
function icon(name) {
  const s = document.createElementNS(NS, "svg"); s.setAttribute("class", "i");
  const u = document.createElementNS(NS, "use"); u.setAttribute("href", `#i-${name}`); s.append(u); return s;
}
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) e.append(kid instanceof Node ? kid : document.createTextNode(kid ?? ""));
  return e;
}
const api = async (path, opts) => {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw Object.assign(new Error(msg), { status: r.status });
  }
  return r.json();
};
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Duração: "8 min" até uma hora, depois "2h32" (nunca "0h08", que parece horário de relógio).
const fmtMin = (m) => { m = Math.round(m); return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}`; };
const pct = (v) => `${Math.round(v * 100)}%`;
const show = (id, on = true) => { $(id).hidden = !on; };
const announce = (t) => { $("live").textContent = ""; setTimeout(() => ($("live").textContent = t), 30); };
// Cores das rotas: 14 famílias diferentes escolhidas à mão (nada de três verdes seguidos), em ordem que
// afasta as parecidas (azul, marinho e anil ficam longe um do outro). Todas com texto branco ≥4,5:1.
// Acima de 14 entregadores: matiz por ângulo áureo, escurecida até o branco passar de 4,5:1.
const PALETTE = ["#1d4ed8", "#c2410c", "#15803d", "#7e22ce", "#b91c1c", "#0e7490", "#a21caf",
  "#78350f", "#be185d", "#4d7c0f", "#1e3a8a", "#475569", "#0f766e", "#4338ca"];
const _colors = [];
const _lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
const _hsl = (h, s, l) => { s /= 100; l /= 100; const k = (n) => (n + h / 30) % 12, a = s * Math.min(l, 1 - l), f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1))); return [f(0), f(8), f(4)].map((x) => Math.round(x * 255)); };
function color(i) {
  if (i < PALETTE.length) return PALETTE[i];
  if (_colors[i]) return _colors[i];
  const h = Math.round((i * 137.508) % 360); let l = i % 2 ? 34 : 44;
  while (l > 16 && 1.05 / (_lum(_hsl(h, 62, l)) + 0.05) < 4.5) l -= 2;
  return (_colors[i] = `hsl(${h} 62% ${l}%)`);
}

function setStatus(id, text, kind = "") {
  const s = $(id); s.hidden = !text; s.textContent = text || ""; s.className = "status" + (kind ? ` ${kind}` : "");
}
function setStep(n) {
  document.querySelectorAll("#steps li").forEach((li) => {
    const k = +li.dataset.step, a = li.querySelector("a");
    li.className = k < n ? "done" : k === n ? "current" : "";
    a.setAttribute("aria-current", k === n ? "step" : "false");
    a.setAttribute("aria-disabled", k > n ? "true" : "false");
    // etapa ainda fechada: diz o que falta, em vez de só aparecer apagada
    a.title = k > n ? (k === 2 ? "Disponível depois de carregar a lista do dia" : "Disponível depois de calcular as rotas") : "";
  });
}
function flash(btn, text, ms = 1800) {
  if (!btn._orig) btn._orig = [...btn.childNodes].map((n) => n.cloneNode(true));
  btn.textContent = text; clearTimeout(btn._t);
  btn._t = setTimeout(() => btn.replaceChildren(...btn._orig.map((n) => n.cloneNode(true))), ms);
}
// Confirmação em duas etapas, no próprio botão (sem alert/confirm nativos). O 2º toque só vale depois de 0,6 s
// (dois toques seguidos não confirmam) e o botão volta ao normal sozinho em 6 s; também desarma ao sair do botão
// ou com Esc. O estado é anunciado para leitores de tela.
function twoStep(btn, armedText, action, armedHint = "Clique de novo para confirmar (vale por 6 segundos), ou Esc para cancelar.") {
  const disarm = () => { clearTimeout(btn._t); if (!btn.classList.contains("armed")) return; btn.classList.remove("armed"); btn.textContent = btn.dataset.label; };
  btn.addEventListener("click", () => {
    if (btn.classList.contains("armed")) {
      if (Date.now() - btn._armedAt < 600) return;
      disarm(); return action();
    }
    btn.dataset.label = btn.textContent; btn.textContent = armedText; btn.classList.add("armed");
    btn._armedAt = Date.now(); btn._t = setTimeout(disarm, 6000);
    announce(`${armedText}. ${armedHint}`);
  });
  btn.addEventListener("blur", () => setTimeout(disarm, 150));
  btn.addEventListener("keydown", (e) => { if (e.key === "Escape") disarm(); });
  btn._disarm = disarm;
}

// ------------------------------------------------------------------ preferências do operador (só neste navegador)
function loadPrefs() { try { return JSON.parse(localStorage.getItem(PREF_KEY)) || {}; } catch { return {}; } }
function savePrefs() {
  try {
    localStorage.setItem(PREF_KEY, JSON.stringify({
      drivers: $("drivers").value, n: $("n-drivers").value, by: $("balance-by").value,
      balance: $("balance").value, zone: $("zone").value, depot: $("depot").value, v: 4, kmtol: $("km-tol").value, ped: $("ped-on").checked, traffic: $("traffic").value,
      tol: toleranceMin() === defaultToleranceMin() ? null : $("tolerance").value, home: C.on,
    }));
    show("saved-note");
  } catch { /* navegação privada: segue sem lembrar */ }
}
// Depois do primeiro envio completo (todos com rota e links), as dicas de primeiro uso recolhem.
// A ajuda continua a um clique: "Como usar", "Como ler esta tela" e os resumos curtos.
const SEASON_KEY = "distribuidor.experiente.v1";
function seasoned() { try { return localStorage.getItem(SEASON_KEY) === "1"; } catch { return false; } }
function markSeasoned() {
  if (seasoned()) return;
  try { localStorage.setItem(SEASON_KEY, "1"); } catch {}
  document.body.classList.add("seasoned");
}
function forgetPrefs() { try { localStorage.removeItem(PREF_KEY); } catch {} $("drivers").value = ""; C.on = {}; show("saved-note", false); updatePlan(); }

// ------------------------------------------------------------------ início
const BY_LABEL = { stops: "paradas", time: "tempo de rota", km: "km rodados" };
const BY_HELP = {
  km: "Prioriza igualar os km de cada entregador; o tempo de rota entra com peso menor. Igualar km aumenta o total rodado.",
  time: "Prioriza igualar o tempo de rota; os km entram com peso menor.",
  stops: "Prioriza igualar a quantidade de paradas; km e tempo entram com peso menor.",
};
// Sem margem de km, as entregas também pesam quando se iguala km ou tempo.
const BY_HELP_NO_MARGIN = {
  km: "Prioriza igualar os km de cada entregador; entregas e tempo entram com peso menor. Igualar km aumenta o total rodado.",
  time: "Prioriza igualar o tempo de rota; entregas e km entram com peso menor.",
};
const METHOD = {
  "tabela": "local, sem IA", "modelo salvo": "formato salvo, sem IA", "colunas indicadas": "colunas indicadas por você",
  "ia-local": "IA local", "ia-anthropic": "IA (API)", "heuristica": "regras simples: confira os nomes",
};
const MASKED = { cpf: "CPF", cnpj: "CNPJ", valor: "valores", telefone: "telefones", email: "e-mails", data: "datas", numero_longo: "números longos" };

async function init() {
  try { history.scrollRestoration = "manual"; } catch {}   // o app decide onde a tela começa (ex.: nas rotas)
  if (matchMedia("(pointer: coarse)").matches) document.querySelector("#drop strong").textContent = "Escolha o arquivo";   // no celular não se arrasta
  document.body.classList.toggle("seasoned", seasoned());
  state.cfg = await api("/api/config");
  const p = loadPrefs();
  $("depot").value = p.depot || state.cfg.default_depot;
  $("ped-field").hidden = state.cfg.pedestrian === false;
  $("ped-on").checked = p.ped !== false; $("traffic").value = ["1", "1.2", "1.4"].includes(p.traffic) ? p.traffic : "1";
  if (p.drivers) { $("drivers").value = p.drivers; show("saved-note"); }
  C.on = p.home || {};
  if (p.n) $("n-drivers").value = p.n;
  const fresh = p.v === 4;   // ajustes de divisão antigos (outra escala) não valem mais
  $("tolerance").value = fresh && p.tol != null ? p.tol : defaultToleranceMin();
  // vazio é uma escolha válida (igualar km); só vale se foi salvo nesta versão das preferências
  $("km-tol").value = fresh && p.kmtol !== undefined ? p.kmtol : Math.round((state.cfg.km_tolerance ?? 0) * 100) || "";
  if (fresh && p.by) $("balance-by").value = p.by;
  $("balance").value = fresh ? p.balance ?? 1 : 1;
  $("zone").value = Math.min(fresh ? p.zone ?? state.cfg.zone_weight : state.cfg.zone_weight, state.cfg.zone_weight_max ?? 0.15);
  state.fromPrefs = fresh && (p.by != null || p.balance != null);
  $("s1ai").textContent = state.cfg.llm.startsWith("nenhuma")
    ? "PDF de intimações é lido pelo modelo fixo. Outros PDFs e texto livre são lidos por regras simples, sem IA: confira os nomes."
    : `PDF de intimações é lido pelo modelo fixo. Outros PDFs e texto livre são lidos com ${state.cfg.llm}.`;

  ["balance", "zone", "balance-by"].forEach((id) => $(id).addEventListener("input", () => { state.fromPrefs = false; }));
  ["balance", "zone", "balance-by", "drivers", "depot", "tolerance", "km-tol", "ped-on", "traffic"].forEach((id) => $(id).addEventListener("input", updatePlan));
  $("drivers").addEventListener("change", refreshPhones);
  // menu "Mais" fecha ao clicar fora ou com Esc
  document.addEventListener("click", (e) => document.querySelectorAll("details.more[open]").forEach((d) => { if (!d.contains(e.target)) d.open = false; }));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") document.querySelectorAll("details.more[open]").forEach((d) => { d.open = false; d.querySelector("summary").focus(); }); });
  document.querySelectorAll("#steps a").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); if (a.getAttribute("aria-disabled") !== "true") $(a.hash.slice(1)).scrollIntoView({ behavior: "smooth", block: "start" }); }));
  twoStepGenerate();
  // abrir o PDF conta como impressão; o botão do meio do mouse também abre, e por isso também conta
  ["click", "auxclick"].forEach((t) => document.addEventListener(t, onPdfClick));
  $("me").addEventListener("click", addMe);
  $("forget").addEventListener("click", forgetPrefs);
  $("map-go").addEventListener("click", sendMapping);
  $("solve").addEventListener("click", solveClick);
  $("solve").addEventListener("blur", () => setTimeout(disarmSolve, 150));
  $("solve").addEventListener("keydown", (e) => { if (e.key === "Escape") disarmSolve(); });
  $("copy-all-routes").addEventListener("click", (e) => copyAll("rota", e.currentTarget, "Todas as rotas copiadas"));
  $("copy-all-links").addEventListener("click", (e) => copyAll("links", e.currentTarget, "Todos os links copiados"));
  $("print-all").addEventListener("click", () => { $("bulk").open = false; printSheets(state.result.drivers, "Rotas do dia"); });
  $("print-summary").addEventListener("click", () => { $("bulk").open = false; printNodes([summarySheet(state.result)], "Resumo do dia"); });
  $("copy-next").addEventListener("click", copyNext);
  twoStep($("wipe"), "Confirmar: apagar tudo", wipe);
  twoStep($("wipe-end"), "Confirmar: apagar tudo", wipe);
  initPresets();
  $("regeo").addEventListener("click", async () => {
    $("regeo").disabled = true; setStatus("regeo-error", "");
    try { await post(`/api/jobs/${state.job}/regeocode`, {}); await refresh(); }
    catch (e) { setStatus("regeo-error", e.message, "err"); } finally { $("regeo").disabled = false; }
  });
  $("copy-fallback").addEventListener("close", (e) => {
    const dlg = e.target, fn = dlg._onPasted; dlg._onPasted = null;
    if (dlg.returnValue === "done" && fn) fn();
    dlg.returnValue = "";
  });
  fabInit();
  memInit();
  $("move-dialog").addEventListener("close", (e) => {
    const dlg = e.target, mv = dlg._move; dlg._move = null;
    if (dlg.returnValue === "go" && mv) commitMove(mv);
    dlg.returnValue = "";
  });
  // etapa ainda fechada: focável e anunciada como indisponível, mas sem levar a lugar nenhum
  $("steps").addEventListener("click", (e) => { const a = e.target.closest("a"); if (a && a.getAttribute("aria-disabled") === "true") e.preventDefault(); });
  const drop = $("drop");
  $("file").addEventListener("change", (e) => { const fs = [...e.target.files]; e.target.value = ""; if (fs.length) upload(fs); });
  ["dragover", "dragenter"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => e.dataTransfer.files.length && upload([...e.dataTransfer.files]));
  updatePlan();
  const saved = (() => { try { return sessionStorage.getItem(JOB_KEY); } catch { return null; } })();
  if (saved) { state.seedList = true; await restore(saved); }
  guideInit();
  mapInit();
  zonesInit(p.pedstart);
  riskInit();
  crewInit();
  kmInit();
  numInit();
}

// ------------------------------------------------------------------ tutorial "Como usar"
// Aberto na primeira visita; depois fica como a pessoa deixou (só neste navegador).
const GUIDE_KEY = "distribuidor.guia.v1";
const SAMPLE_CSV = [
  "ENDEREÇO;NOME;COD_RASTREIO",
  "Rua dos Andradas, 1000, Centro Histórico;Cliente Exemplo 1;BR000000001BR",
  "Av. Ipiranga, 6681, Partenon;Cliente Exemplo 2;BR000000002BR",
  "Av. Protásio Alves, 2000, Petrópolis;Cliente Exemplo 3;BR000000003BR",
  "Rua Padre Chagas, 300 apto 402, Moinhos de Vento;Cliente Exemplo 4;BR000000004BR",
].join("\r\n");

// Onde fica o tutorial: em tela larga e sem resultado, é o conteúdo da coluna da direita (ao lado da área
// de envio); no celular, ou com rotas na tela, fica recolhido no topo e abre pelo botão "Como usar".
const WIDE = matchMedia("(min-width: 1180px)");
function placeGuide() {
  const g = $("guide"); if (!g || !g.dataset.ready) return;
  // só sem lista aberta: com lista, a coluna larga é da revisão e dos entregadores
  const home = WIDE.matches && !document.body.classList.contains("has-result") && !document.body.classList.contains("has-job");
  const where = home ? $("guide-home") : $("guide-top");
  if (g.parentElement !== where.parentElement || g.previousElementSibling !== where) where.after(g);
  g.classList.toggle("in-home", home);
  const closed = (() => { try { return localStorage.getItem(GUIDE_KEY) === "fechado"; } catch { return false; } })();
  state.placing = true; g.open = home ? !closed : false; state.placing = false;
}

function guideInit() {
  const g = $("guide");
  g.dataset.ready = "1";
  g.addEventListener("toggle", () => {
    if (!state.placing && g.classList.contains("in-home")) { try { localStorage.setItem(GUIDE_KEY, g.open ? "aberto" : "fechado"); } catch {} }
  });
  WIDE.addEventListener("change", placeGuide);
  placeGuide();
  g.querySelectorAll("[data-go]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); $(a.dataset.go).scrollIntoView({ behavior: "smooth", block: "start" }); }));
  $("guide-depot").textContent = `o ponto padrão (${state.cfg.default_depot.split(",").slice(0, 2).join(",")})`;
  const local = ["local", "cache", "fake"].includes(state.cfg.geocoder);
  const ttl = `${Math.round(state.cfg.job_ttl_minutes / 60)} h`;
  $("guide-privacy").textContent = state.cfg.offline
    ? `Modo isolado: a lista fica só na memória deste computador e some ao fechar o app (ou depois de ${ttl} sem uso). Nenhuma conexão sai daqui; a única exceção é a busca de atualização do mapa, feita ao abrir e antes de qualquer lista.`
    : `A lista fica só na memória deste computador e some ao apagar os dados ou depois de ${ttl} sem uso. ${local ? "Os endereços são localizados aqui mesmo, sem internet." : "Neste modo, os endereços (sem nomes) são consultados no OpenStreetMap pela internet; para não enviar nada, use o executável do pen drive."}`;
  $("guide-sample").addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob(["﻿" + SAMPLE_CSV], { type: "text/csv;charset=utf-8" }));
    const a = el("a", { href: url, download: "modelo-entregas.csv" }); document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    announce("Modelo de planilha baixado");
  });
}

// ------------------------------------------------------------------ pacote de mapa: versão e atualização
// A verificação só acontece sem lista aberta e só baixa o manifesto: nenhum dado de entrega sai daqui.
const fmtMB = (b) => `${Math.max(1, Math.round(b / 1e6))} MB`;
const fmtVer = (v) => { const m = /^(\d{4})[.-](\d{2})[.-](\d{2})/.exec(v || ""); return m ? `${m[3]}/${m[2]}/${m[1]}` : v || ""; };
const LATER_KEY = "distribuidor.mapa.depois";

function renderFoot(s) {
  const i = s.installed;
  const base = i?.ibge?.date ? `Endereços: IBGE, Censo 2022 (base de ${fmtVer(i.ibge.date)})` : "sem a base de endereços do IBGE";
  $("foot-map").textContent = i ? `Mapa offline: dados de ${fmtVer(i.version)} · ${base} · © colaboradores do OpenStreetMap` : "Mapa offline não instalado";
  const net = $("foot-net"); net.replaceChildren();
  if (s.isolated) net.append(el("span", { class: "on" }, "Modo isolado ativo"), ": nenhuma conexão sai deste computador");
  else net.append("Modo de desenvolvimento: conexões externas permitidas");
  $("map-check").checked = !!s.prefs.verificar_mapa;
}

function banner({ title, detail = "", kind = "", go = null, goLabel = "Baixar", later = true, meter = null }) {
  const b = $("map-update");
  b.className = "banner" + (kind ? ` ${kind}` : "");
  $("map-update-title").textContent = title; $("map-update-detail").textContent = detail;
  $("map-update-go").hidden = !go; $("map-update-go").lastChild.textContent = ` ${goLabel}`; $("map-update-go").onclick = go;
  $("map-update-later").hidden = !later;
  $("map-update-meter").hidden = meter == null;
  if (meter != null) $("map-update-meter").firstElementChild.style.width = `${Math.round(meter * 100)}%`;
  b.hidden = false;
}

async function mapInit() {
  $("map-update-later").addEventListener("click", () => { $("map-update").hidden = true; try { sessionStorage.setItem(LATER_KEY, "1"); } catch {} });
  $("map-check").addEventListener("change", async (e) => {
    await post("/api/mapa/preferencia", { verificar: e.target.checked }).catch(() => {});
    announce(e.target.checked ? "O app vai procurar atualização do mapa ao abrir" : "O app não vai mais procurar atualização do mapa");
  });
  let s;
  try { s = await api("/api/mapa"); } catch { return; }
  renderFoot(s);
  const later = (() => { try { return sessionStorage.getItem(LATER_KEY); } catch { return null; } })();
  if (!s.installed && (!s.prefs.verificar_mapa || state.job)) {
    return banner({ title: "Mapa offline não instalado", kind: "err", later: false,
      detail: "Sem ele, ruas e endereços não são encontrados. Ative “Procurar atualização do mapa ao abrir” e reabra o app com internet, ou copie a pasta “mapa” de outro computador." });
  }
  if (state.job || !s.prefs.verificar_mapa || later) return;
  const c = await post("/api/mapa/verificar", {}).catch(() => null);
  if (!c) return;
  if (c.state === "available") {
    const first = !s.installed;
    const base = c.ibge && c.ibge > (c.installed_ibge || "") ? ` Inclui a base de endereços do IBGE de ${fmtVer(c.ibge)}.` : "";
    banner({
      title: first ? "Baixe o mapa offline para começar" : base && c.version === c.installed ? "Existe uma base de endereços mais nova" : "Existe uma atualização do mapa disponível",
      detail: (first ? `Ruas e endereços de Porto Alegre, ${fmtMB(c.size)}. Depois disso o app funciona sem internet.`
        : `Dados de ${fmtVer(c.version)}, ${fmtMB(c.size)}. O mapa atual (${fmtVer(c.installed)}) continua valendo até terminar.`) + base,
      go: downloadMap, goLabel: first ? "Baixar mapa" : "Baixar", later: !first,
    });
  } else if (!s.installed) {
    banner({ title: "Mapa offline não instalado", kind: "err", later: false,
      detail: c.state === "offline" ? "Sem conexão para baixar agora. Conecte à internet e reabra o app, ou copie a pasta “mapa” de outro computador."
        : `Não foi possível conferir o mapa disponível (${c.detail || c.state}). Tente reabrir o app.` });
  }
}

async function downloadMap() {
  $("map-update-go").disabled = true;
  try { await post("/api/mapa/baixar", {}); } catch (e) {
    $("map-update-go").disabled = false;
    return banner({ title: "Não foi possível baixar o mapa", detail: e.message, kind: "err", go: downloadMap, goLabel: "Tentar de novo" });
  }
  for (;;) {
    const s = await api("/api/mapa").catch(() => null);
    const d = s?.download || {};
    if (d.state === "downloading") {
      const f = d.total ? d.done / d.total : 0;
      banner({ title: "Baixando o mapa…", detail: `${fmtMB(d.done)} de ${fmtMB(d.total)}. Pode continuar usando o app.`, meter: f, later: false });
    } else if (d.state === "verifying" || d.state === "installing") {
      banner({ title: "Conferindo a assinatura e instalando…", detail: "O mapa só é usado se a assinatura e o conteúdo conferem.", meter: 1, later: false });
    } else if (d.state === "done") {
      renderFoot(s); $("map-update-go").disabled = false;
      banner({ title: `Mapa atualizado: dados de ${fmtVer(d.version)}`, kind: "ok", later: false,
        detail: "As próximas rotas já usam o mapa novo. A versão anterior fica guardada." });
      announce("Mapa atualizado");
      if (state.cfg) state.cfg.basemap = true;
      setTimeout(() => { $("map-update").hidden = true; }, 8000);
      return;
    } else if (d.state === "error") {
      $("map-update-go").disabled = false;
      return banner({ title: "O download do mapa falhou", detail: `${d.detail || "Erro desconhecido"}. O mapa atual continua valendo.`, kind: "err", go: downloadMap, goLabel: "Tentar de novo" });
    }
    await sleep(700);
  }
}

// Recarregar a página não perde o resultado: o servidor guarda o processamento até 10 h sem uso.
async function restore(id) {
  try {
    const j = await api(`/api/jobs/${id}`);
    state.job = id; show("wipe"); setHasJob(true);
    if (j.state === "mapear") return renderMapping(j.mapping);
    if (j.state === "lendo" || j.state === "geocodificando") return pollIngest();
    // cálculo guardado desta lista: ela foi lida, e o erro é do cálculo (sem ele, é da leitura)
    if (j.state === "erro" && loadCalc()?.job !== id) { setStatus("s1status", j.error, "err"); return; }
    renderIngest(j);
    // a lista já voltou: cálculo que falhou aparece onde sempre aparece, e não como falha ao recuperar
    try {
      if (j.state === "erro") throw calculationError(j.error);
      if (j.state === "calculando") return await awaitResult();
    } catch (e) { if (!e.calculation) throw e; setStatus("s2status", e.message, "err"); announce(e.message); return; }
    if (j.state === "pronto") renderResult(await fetchResult());
  } catch (e) {
    if (e.status === 404) { clearSession(); state.job = null; setHasJob(false); show("wipe", false); return; }
    // falha que passa (rede, servidor ocupado): nada é apagado, e o botão de apagar continua à mão
    state.job = id; show("wipe");
    setStatus("s1status", `Não consegui recuperar a lista (${e.message}). Recarregue a página para tentar de novo.`, "err");
  }
}

// Tudo o que este navegador guardou sobre a lista: ao apagar, ao trocar de arquivo e quando ela já não existe.
function clearSession() {
  try { sessionStorage.removeItem(JOB_KEY); sessionStorage.removeItem(PRESET_KEY); } catch {}
  clearSent(); clearWho(); kmForget(); clearPrinted(); clearCalc(); clearAbsent();
}

// Mesmo comportamento das outras confirmações (twoStep): sem prazo; desarma ao sair do botão ou com Esc.
// Com a lista vazia não há o que perder, então gera direto.
function twoStepGenerate() {
  const nb = $("gen");
  const disarm = () => { if (nb.classList.contains("armed")) { nb.classList.remove("armed"); nb.textContent = "Gerar lista"; } };
  nb.addEventListener("click", () => {
    if (!$("drivers").value.trim() || nb.classList.contains("armed")) { disarm(); return generateList(); }
    nb.classList.add("armed"); nb.textContent = "Substituir a lista atual?";
    announce("Substituir a lista atual? Clique de novo para confirmar, ou Esc para cancelar.");
  });
  nb.addEventListener("blur", () => setTimeout(disarm, 150));
  nb.addEventListener("keydown", (e) => { if (e.key === "Escape") disarm(); });
}

function generateList() {
  const n = Math.max(1, Math.min(40, parseInt($("n-drivers").value) || 1));
  $("drivers").value = Array.from({ length: n }, (_, i) => `Entregador ${i + 1}`).join("\n");
  updatePlan();
}

// ------------------------------------------------------------------ etapa 1: arquivo
// Com uma lista aberta, a área de envio encolhe para uma linha (trocar o arquivo) e a tela larga
// passa a ser do trabalho: revisão e entregadores, sem o tutorial ao lado.
function setHasJob(on) {
  document.body.classList.toggle("has-job", on);
  const coarse = matchMedia("(pointer: coarse)").matches;
  document.querySelector("#drop strong").textContent = on ? "Trocar o arquivo" : coarse ? "Escolha o arquivo" : "Escolha ou arraste o arquivo";
  placeGuide();
}
function resetPanels() {
  state.result = null; state.sent = []; state.printed = []; state.reprint = []; newRound(); state.tally = state.printBlock = null; document.body.classList.remove("has-result"); placeGuide();
  ["review-card", "left-out", "s2", "s3", "map-card"].forEach((i) => show(i, false));
  show("s1report", false); state.lastDiscard = null; $("empty-busy").hidden = true; setStatus("s2status", ""); setStep(1);
}

async function upload(files) {
  if (state.job) await api(`/api/jobs/${state.job}`, { method: "DELETE" }).catch(() => {});
  resetPanels(); setStatus("s1status", files.length > 1 ? `Enviando ${files.length} arquivos…` : "Enviando…");
  const fd = new FormData(); files.forEach((f) => fd.append("file", f));
  try {
    const { job_id } = await api("/api/upload", { method: "POST", body: fd });
    state.job = job_id; state.seedList = true; clearSession(); show("wipe"); setHasJob(true);
    try { sessionStorage.setItem(JOB_KEY, job_id); } catch {}
    await pollIngest();
  } catch (e) { setStatus("s1status", e.message, "err"); }
}

async function pollIngest() {
  for (;;) {
    const j = await api(`/api/jobs/${state.job}`);
    if (j.state === "erro") return setStatus("s1status", j.error, "err");
    if (j.state === "mapear") { setStatus("s1status", ""); return renderMapping(j.mapping); }
    if (j.state === "revisao") { setStatus("s1status", ""); show("map-card", false); return renderIngest(j); }
    const [a, b] = j.progress;
    setStatus("s1status", j.state === "geocodificando" && b ? `${j.message} (${a}/${b})` : j.message || "Processando…");
    await sleep(1200);
  }
}

function chip(text, kind = "") { return el("span", { class: "chip" + (kind ? ` ${kind}` : "") }, text); }

// Localizada só por coordenadas (ex.: intimação não lida), a entrega não tem endereço escrito.
const BY_COORDS = "localizada por coordenadas";
const addrText = (x) => x.address || BY_COORDS;
// O mesmo nas listas da revisão, onde a entrega também pode estar ainda sem endereço e sem posição.
const stopAddr = (s) => s.address || (s.lat != null ? BY_COORDS : "");

// Conta das intimações: cada recebida está numa das parcelas. Parcela zero não aparece.
function tallyText(t) {
  if (!t) return "";
  const part = (n, one, many = one) => (n ? [`${n} ${n > 1 ? many : one}`] : []);
  return `${t.received} recebida${t.received > 1 ? "s" : ""} = ` + [
    ...(t.calculated ? part(t.routes, "nas rotas") : part(t.routes, "localizada", "localizadas")),
    ...part(t.late, "localizada depois do cálculo", "localizadas depois do cálculo"),
    ...part(t.out, "fora"), ...part(t.unread, "não lida", "não lidas"), ...part(t.repeated, "repetida", "repetidas"),
  ].join(" + ");
}
// PDF das rotas travado: o motivo aparece ao lado de cada link. Quem recusa o pedido é o servidor.
function lockText(b) {
  if (b.reason === "lista_mudou") return "A lista mudou: recalcule para imprimir";
  return `Resolva ${b.n} ${b.n > 1 ? "intimações não lidas" : "intimação não lida"} para imprimir`;
}
// Envelopes que saem sem número: as páginas do PDF original (de cada um, quando há mais de um).
function unstampedText(groups) {
  const n = groups.reduce((t, g) => t + g.pages.length, 0);
  const list = (g) => `${g.file ? `${g.file}: ` : ""}${g.pages.slice(0, 30).join(", ")}${g.pages.length > 30 ? "…" : ""}`;
  return `${n} ${n > 1 ? "intimações vão sair" : "intimação vai sair"} sem número no envelope: há texto, imagem ou desenho no lugar dele, `
    + `ou não foi possível conferir. Página${n > 1 ? "s" : ""} do PDF original: ${groups.map(list).join("; ")}.`;
}
function paintPrintLock() {
  const block = state.printBlock;
  document.querySelectorAll("a[data-pdf]").forEach((a) => {
    if (a.nextElementSibling?.classList.contains("lock-why")) a.nextElementSibling.remove();
    if (block) {
      a.removeAttribute("href"); a.setAttribute("role", "link"); a.setAttribute("aria-disabled", "true");
      if (!a.hidden) a.after(el("span", { class: "lock-why" }, lockText(block)));
    } else {
      a.href = pdfHref(a.dataset.pdf); a.removeAttribute("role"); a.removeAttribute("aria-disabled");
    }
  });
}
// Conta (no relatório e no resumo das rotas) e trava, conforme a última resposta do servidor.
function paintJobState() {
  const text = tallyText(state.tally);
  for (const id of ["report-tally", "summary-tally"]) {
    const p = $(id); if (p) { p.textContent = text; p.hidden = !text; }
  }
  paintPrintLock();
}
function syncJobState(j) { state.tally = j.tally; state.printBlock = j.print_block; paintJobState(); }

// Envio com vários arquivos: quanto veio de cada um, o que foi repetido e o que não deu para ler.
function filesList(files) {
  return el("ul", { class: "files" }, ...files.map((f) => el("li", { class: f.error ? "bad" : "" },
    el("strong", {}, f.name), " · ",
    f.error ? `não lido: ${f.error}`
      : `${f.stops} entrega${f.stops === 1 ? "" : "s"}${f.duplicates ? ` (${f.duplicates} repetida${f.duplicates === 1 ? "" : "s"} de outro arquivo, ignorada${f.duplicates === 1 ? "" : "s"})` : ""}`
        + (f.joined ? ` (${f.joined} já ${f.joined === 1 ? "estava" : "estavam"} em outro arquivo: só as páginas foram juntadas)` : ""))));
}

function renderIngest(j) {
  const c = j.counts, r = j.report;
  state.okCount = c.ok || 0;
  state.multiFile = (j.files || []).length > 1;
  state.fromPdf = (j.files || []).some((f) => f.method === "intimação de protesto");
  const box = $("s1report"); box.replaceChildren(); show("s1report");
  box.append(
    el("p", { class: "tally", id: "report-tally", hidden: "" }),
    el("div", { class: "chips" },
      chip(`${c.ok || 0} localizados`, "ok"),
      ...(c.revisar ? [chip(`${c.revisar} para revisar`, "warn")] : []),
      chip(`leitura: ${r.method.split("+").map((m) => METHOD[m] || m).join(" + ")}`),
      ...r.dropped_columns.map((d) => chip(`coluna ignorada: ${d}`)),
      ...Object.entries(r.masked).map(([k, v]) => chip(`${v} ${MASKED[k] || k} removidos do texto`)),
    ),
    ...(state.multiFile ? [filesList(j.files)] : []),
    ...r.notes.map((n) => el("p", { class: "hint" }, n)),
  );
  renderReview(j.review);
  state.leftOut = j.left_out; state.discarded = j.discarded || [];
  state.risk = j.risk || []; state.riskIncluded = j.risk_included || [];
  renderLeftOut();
  syncJobState(j);
  show("s2"); setStep($("s3").hidden ? 2 : 3); zonesOnIngest(); if (typeof riskOnIngest === "function") riskOnIngest();
  state.ingestSeq = (state.ingestSeq || 0) + 1;
  if (state.seedList) {      // só na abertura da lista: depois disso, o campo é do operador
    state.seedList = false;
    // com zonas marcadas e sem exigir entregador, o campo fica vazio: cada zona pode virar uma rota
    zonesReady.then(() => { if (!$("drivers").value.trim() && !(zActive().length && !Z.require)) generateList(); });
  }
  updatePlan();
}

// Intimações que não entram em nenhuma rota: um PDF só, com as páginas originais, para imprimir.
function renderLeftOut() {
  const c = state.leftOut || {}, gone = state.discarded || [], risky = state.risk || [], back = state.riskIncluded || [];
  const d = c.descartado || 0, z = c.risco || 0, r = c.revisar || 0, u = c.nao_lidas || 0, n = d + z + r + u, href = `/api/jobs/${state.job}/paginas.pdf?fora=1`;
  show("left-out", n > 0 || gone.length > 0 || risky.length > 0 || back.length > 0);
  const parts = [...(d ? [`${d} descartada${d > 1 ? "s" : ""}`] : []), ...(z ? [`${z} em zona de risco`] : []), ...(r ? [`${r} sem resolver na revisão`] : []), ...(u ? [`${u} não lida${u > 1 ? "s" : ""}`] : [])];
  const txt = n ? `${n} intimaç${n > 1 ? "ões não entram" : "ão não entra"} nas rotas: ${parts.join(" e ")}.` : "";
  const extra = n && c.sem_pdf ? ` ${c.sem_pdf} sem página em PDF ${c.sem_pdf > 1 ? "não saem" : "não sai"} na impressão.` : "";
  const noPdf = [...(gone.length ? [`${gone.length} descartada${gone.length > 1 ? "s" : ""}`] : []), ...(risky.length ? [`${risky.length} em zona de risco`] : [])];
  $("left-out-text").textContent = txt ? txt + extra
    : noPdf.length ? `${noPdf.join(" e ")}.` : back.length ? "Nenhuma entrega fora das rotas." : "";
  $("left-out-pdf").href = $("pdf-out").href = href;
  show("left-out-pdf", n > 0); show("pdf-out", n > 0);
  $("discarded-list").replaceChildren(...gone.map((s) => el("li", {},
    el("span", {}, el("strong", {}, s.name), el("span", { class: "muted" },
      [stopAddr(s), s.code, s.pages?.length ? `página ${s.pages[0]}` : ""].filter(Boolean).join(" · "))),
    el("button", { class: "link", "aria-label": `Devolver ${s.name} à revisão`, onclick: async () => {
      try {
        await api(`/api/jobs/${state.job}/stops/${s.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ restore: true }) });
      } catch (e) { announce(e.message); $("left-out-text").textContent = e.message; return; }
      state.lastDiscard = null; await refresh();
      $("review-list").querySelector(`.row[data-id="${s.id}"] input`)?.focus();
      announce(`${s.name} voltou para a revisão`);
    } }, "Devolver à revisão"))),
    ...risky.map((s) => riskItem(s, "incluir", `Incluir ${s.name} na rota só hoje`, "Incluir mesmo assim (só hoje)", `${s.name} entra nas rotas de hoje`)),
    ...back.map((s) => riskItem(s, "excluir", `Tirar ${s.name} das rotas de novo`, "Voltar para zona de risco", `${s.name} voltou para a zona de risco`)));
  const slot = $("summary-out");
  if (slot) {
    const any = n > 0 || gone.length > 0 || risky.length > 0;   // lista de planilha: sem página, mas o aviso vale
    slot.hidden = !any;
    slot.replaceChildren(...(any ? [icon("alert"), ` ${n ? txt : `${noPdf.join(" e ")}.`} `,
      ...(n ? [el("a", { href, target: "_blank", rel: "noopener" }, "Imprimir (PDF, nova aba)")] : [])] : []));
  }
}

async function refresh() { renderIngest(await api(`/api/jobs/${state.job}`)); }

// Entrega em zona de risco: fica fora do dia, ou entra só hoje (a decisão não é salva para outras listas).
function riskItem(s, choice, label, text, done) {
  const tag = choice === "incluir" ? "Zona de risco" : "Incluída hoje, em zona de risco";
  return el("li", { "data-id": String(s.id) },
    el("span", {}, el("strong", {}, s.name), " ", el("span", { class: "risk-tag" }, `${tag}${s.risk ? `: ${s.risk}` : ""}`),
      el("span", { class: "muted" }, [stopAddr(s), s.code, s.pages?.length ? `página ${s.pages[0]}` : ""].filter(Boolean).join(" · "))),
    el("button", { class: "link", "aria-label": label, onclick: async () => {
      try {
        await api(`/api/jobs/${state.job}/stops/${s.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ risk: choice }) });
      } catch (e) { announce(e.message); $("left-out-text").textContent = e.message; return; }
      await refresh(); announce(done);
    } }, text));
}

function renderReview(list) {
  const undo = state.lastDiscard;
  show("review-card", list.length > 0 || !!undo);
  $("review-count").textContent = `(${list.length})`;
  const box = $("review-list"); box.replaceChildren();
  list.forEach((s, idx) => {
    if (undo && undo.index === idx) box.append(undoRow(undo));
    const addr = el("input", { type: "text", value: s.address, "aria-label": `Endereço de ${s.name}`, placeholder: s.unread && s.lat == null ? "endereço que está na página" : null });
    const coords = el("input", { type: "text", placeholder: "lat, lon do Google Maps", "aria-label": `Coordenadas de ${s.name}` });
    const err = el("div", { class: "err", role: "alert", hidden: "" });
    // Depois de cada ação a lista é refeita: o foco vai para a próxima entrega (ou para o que sobrar),
    // em vez de cair no começo da página.
    const act = async (body, msg, discard) => {
      try {
        await api(`/api/jobs/${state.job}/stops/${s.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        state.lastDiscard = discard ? { s, index: idx } : null;
        await refresh();
        focusReview(idx, discard);
        announce(msg);
      } catch (e) { err.textContent = e.message; err.hidden = false; }   // o foco fica no botão usado
    };
    // Lista vinda do PDF de intimações: em que página está e um atalho para ver o original
    const pg = s.pages && s.pages.length ? el("div", { class: "where" },
      `${state.multiFile && s.file ? s.file : "PDF"}: página ${s.pages[0]}${s.pages.length > 1 ? `–${s.pages[s.pages.length - 1]}` : ""}`,
      s.code ? ` · ${s.code}` : "", " · ",
      el("a", { href: `/api/jobs/${state.job}/paginas.pdf?stop=${s.id}`, target: "_blank", rel: "noopener" }, "ver no PDF (nova aba)")) : null;
    box.append(el("div", { class: "row", "data-id": String(s.id) },
      el("div", {}, el("div", { class: "who" }, s.name), el("div", { class: "why" }, s.reason), ...(pg ? [pg] : []),
        ...(!s.address && s.lat != null ? [el("div", { class: "where" }, BY_COORDS)] : []),
        ...(s.apart ? [el("div", { class: "where" }, "vai separada: não trava a impressão")] : [])),
      addr, coords,
      el("div", { class: "btns" },
        ...(s.risk && s.lat != null ? [
          el("button", { onclick: () => act({ risk: "incluir" }, `${s.name} entra nas rotas de hoje`) }, "Incluir na rota"),
          el("button", { class: "ghost danger", onclick: () => act({ risk: "excluir" }, `${s.name} foi para a zona de risco`) }, "Zona de risco")] : []),
        // CEP e endereço não combinam: a posição achada só vale se o operador aceitar
        ...(s.suggested ? [el("button", { class: "ghost", title: "Usa o ponto aproximado que o mapa achou (rua ou trecho do CEP)", onclick: () => act({ accept: true }, `Posição de ${s.name} aceita`) }, "Aceitar posição")] : []),
        el("button", { onclick: () => act({ address: addr.value }, `Endereço de ${s.name} procurado de novo`) }, "Buscar"),
        el("button", { onclick: () => (coords.value.trim() ? act({ coords: coords.value }, `Coordenadas de ${s.name} usadas`) : ((err.textContent = "Cole as coordenadas no formato lat, lon."), (err.hidden = false), coords.focus())) }, "Usar coords"),
        ...(s.unread && s.lat == null ? [el("button", { class: "ghost apart", onclick: async () => {
          await act({ apart: !s.apart }, s.apart ? `${s.name} não vai mais separada` : `${s.name} vai separada`);
          $("review-list").querySelector(`.row[data-id="${s.id}"] button.apart`)?.focus();
        } }, s.apart ? "Desfazer: vai separada" : "Vai separada")] : []),
        el("button", { class: "ghost danger", onclick: () => act({ discard: true }, `${s.name} descartado. O botão Desfazer está no lugar da entrega.`, true) }, "Descartar")),
      err,
    ));
  });
  if (undo && undo.index >= list.length) box.append(undoRow(undo));
}

// O desfazer fica no lugar da entrega descartada até a próxima ação na lista (sem prazo).
function undoRow(u) {
  return el("div", { class: "row undone" },
    el("span", {}, `Descartado: ${u.s.name}.`),
    el("button", { class: "link", onclick: async () => {
      await api(`/api/jobs/${state.job}/stops/${u.s.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ restore: true }) });
      state.lastDiscard = null; await refresh();
      $("review-list").querySelector(`.row[data-id="${u.s.id}"] input`)?.focus();
      announce(`${u.s.name} voltou para a revisão`);
    } }, "Desfazer"));
}
function focusReview(idx, discarded) {
  const rows = [...$("review-list").querySelectorAll(".row:not(.undone)")];
  const target = discarded ? $("review-list").querySelector(".row.undone button")
    : rows[Math.min(idx, rows.length - 1)]?.querySelector("input");
  (target || $("s2").querySelector("h2"))?.focus({ preventScroll: false });
}

// ------------------------------------------------------------------ mapeamento de colunas
const HEADER_GUESS = { name: /nome|cliente|destinat|quem|pessoa/i, addr: /endere|logradouro|rua|destino|local|ponto/i, code: /rastre|codigo|cod|etiqueta|objeto/i };
const CONTENT_GUESS = {
  addr: /\b(rua|r\.|av\.?|avenida|travessa|estrada|alameda|pra[cç]a|beco|rod\.?|rodovia)\b/i,
  name: /^[A-Za-zÀ-ÿ'.\- ]+\s[A-Za-zÀ-ÿ'.\- ]+$/,
  code: /^(?=.*\d)[A-Za-z0-9-]{5,}$/,
};
function guessColumns(m) {
  const usable = m.headers.filter((h) => !h.sensitive), used = new Set(), g = {};
  for (const k of ["addr", "name", "code"]) {
    const h = usable.find((h) => HEADER_GUESS[k].test(h.name) && !used.has(h.index));
    if (h) { g[k] = h.index; used.add(h.index); }
  }
  for (const k of ["addr", "name", "code"]) {
    if (g[k] != null) continue;
    let best = null, bestScore = 0.6;
    for (const h of usable) {
      if (used.has(h.index)) continue;
      const score = m.sample.filter((r) => CONTENT_GUESS[k].test((r[h.index] || "").trim())).length / Math.max(m.sample.length, 1);
      if (score >= bestScore) { best = h.index; bestScore = score; }
    }
    if (best != null) { g[k] = best; used.add(best); }
  }
  return g;
}
function renderMapping(m) {
  show("map-card"); setStatus("map-error", "");
  const mf = $("map-file");
  mf.hidden = !(m.file_total > 1);
  mf.textContent = m.file_total > 1 ? `Arquivo ${m.file_index} de ${m.file_total}: ${m.file}` : "";
  const head = el("tr", {}, ...m.headers.map((h) => el("th", { class: h.sensitive ? "sens" : "" }, h.sensitive ? icon("lock") : "", " ", h.name || `coluna ${h.index + 1}`)));
  const body = m.sample.map((r) => el("tr", {}, ...m.headers.map((h) => el("td", { class: h.sensitive ? "sens" : "" }, h.sensitive ? "oculto" : r[h.index] ?? ""))));
  $("map-table").replaceChildren(el("table", {}, el("thead", {}, head), el("tbody", {}, body)));
  const guess = guessColumns(m), main = ["addr", "name", "code"];
  for (const [boxId, keys] of [["map-main", main], ["map-extra", m.fields.map((f) => f.key).filter((k) => !main.includes(k))]]) {
    const box = $(boxId); box.replaceChildren();
    for (const key of keys) {
      const f = m.fields.find((x) => x.key === key);
      const sel = el("select", { id: `map-${key}`, "data-key": key }, el("option", { value: "" }, "não usar"),
        ...m.headers.filter((h) => !h.sensitive).map((h) => el("option", { value: h.index }, h.name || `coluna ${h.index + 1}`)));
      if (guess[key] != null) sel.value = guess[key];
      box.append(el("div", { class: "field" }, el("label", { for: `map-${key}` }, f.label + (key === "addr" ? " (obrigatório)" : "")), sel));
    }
  }
  $("map-card").scrollIntoView({ behavior: "smooth", block: "start" });
}
async function sendMapping() {
  const columns = {};
  document.querySelectorAll("#map-card select[data-key]").forEach((s) => (columns[s.dataset.key] = s.value === "" ? null : parseInt(s.value)));
  if (columns.addr == null) return setStatus("map-error", "Escolha a coluna do endereço para continuar.", "err");
  try {
    await post(`/api/jobs/${state.job}/mapping`, { columns, header_row: $("map-header").checked, remember: $("map-remember").checked });
    show("map-card", false); setStatus("s1status", "Lendo com as colunas indicadas…"); await pollIngest();
  } catch (e) { setStatus("map-error", e.message, "err"); }
}

// ------------------------------------------------------------------ etapa 2: entregadores
// Telefone do entregador (opcional): só dígitos com DDI 55. Fica no navegador; nunca vai ao servidor.
function phoneOf(part) {
  if (!/^\+?[\d\s().-]+$/.test(part)) return null;
  let d = part.replace(/\D/g, "");
  if (d.length === 10 || d.length === 11) d = "55" + d;
  return d.length >= 12 && d.length <= 13 ? d : null;
}
function parseDrivers() {
  return $("drivers").value.split("\n").map((l) => l.trim()).filter(Boolean).map((line, i) => {
    // "Nome" sozinho = sai do ponto padrão; "Nome; endereço ou lat, lon; telefone" (cada parte opcional)
    const [label, ...rest] = line.split(";").map((s) => s.trim());
    let phone = null;
    const parts = rest.filter((p) => { const ph = p && phoneOf(p); if (ph && !phone) { phone = ph; return false; } return !!p; });
    const where = parts.join("; ");
    const m = where.match(/^(-?\d{1,2}[.,]\d+)\s*[,; ]\s*(-?\d{1,3}[.,]\d+)$/);
    const start = !where ? {} : m ? { lat: parseFloat(m[1].replace(",", ".")), lon: parseFloat(m[2].replace(",", ".")) } : { address: where };
    const name = label || `Entregador ${i + 1}`;
    return { label: name, start: crewStart(name, start), phone };
  });
}
// Telefones por nome: os da lista atual e, por cima, os digitados em "Quem leva?" (valem também para um resultado
// restaurado). O digitado vale até a lista mudar o telefone daquele nome.
const listPhones = () => Object.fromEntries(parseDrivers().filter((d) => d.phone).map((d) => [d.label, d.phone]));
function phoneByLabel() {
  const list = listPhones(), out = { ...list };
  for (const [name, t] of Object.entries(loadPhones())) if ((list[name] || "") === t.over) out[name] = phoneOf(t.phone);
  return out;
}
const waUrl = (phone, text) => `https://wa.me/${phone}?text=${encodeURIComponent(text)}`;
// Tolerância por entrega, em minutos inteiros (0 a 30).
const defaultToleranceMin = () => Math.round((state.cfg.delivery_tolerance_seconds ?? 60) / 60);
const toleranceMin = () => Math.max(0, Math.min(30, Math.round(parseFloat($("tolerance").value) || 0)));
// Faixa de km em torno da média (fração) ou null = igualar os km.
const kmTolerance = () => { const v = parseFloat($("km-tol").value); return Number.isFinite(v) && v > 0 ? Math.min(v, 100) / 100 : null; };
const BY_WHAT = { stops: "o número de paradas", time: "o tempo de rota", km: "os km rodados" };
// O valor da barra é uma proporção entre dois objetivos que puxam em direções opostas.
function balanceScale(by) {
  const margin = kmTolerance() !== null;
  const also = by === "stops" ? "km e tempo também entram" : by === "time" ? (margin ? "os km também entram" : "entregas e km também entram")
    : margin ? "o tempo também entra" : "entregas e tempo também entram";
  return `0% = só agrupar por proximidade (menos km no total, carga desigual); 100% = redistribuir as paradas até igualar a carga, com prioridade para ${BY_WHAT[by]} (${also}), mesmo que o total de km suba. Valores do meio aceitam alguma diferença para não subir tanto o total.`;
}
function balanceNow(b) {
  const now = b === 0 ? "sem equilíbrio: um entregador pode ficar com bem mais trabalho que outro."
    : b < 0.4 ? "equilíbrio leve: total de km baixo, mas a carga ainda varia bastante."
    : b < 0.75 ? "equilíbrio moderado."
    : "equilíbrio forte: carga bem parecida entre os entregadores, com mais km no total.";
  return `Agora (${pct(b)}): ${now}`;
}
const ZONE_SCALE = "A zona só desempata: com no máximo 15% de peso, a carga vem antes. 0% ignora as zonas; 15% faz cada entregador preferir paradas da mesma zona quando isso não piora o equilíbrio.";
function zoneNow(z) {
  const now = z === 0 ? "as zonas são ignoradas."
    : z < 0.06 ? "zonas pesam pouco."
    : z < 0.11 ? "zonas pesam de forma moderada."
    : "peso máximo das zonas: ainda assim, a carga manda.";
  return `Agora (${pct(z)}): ${now}`;
}
// ---- predefinições da divisão: duas escolhas com nome cobrem o uso diário; "Personalizado" abre os controles
const PRESETS = {
  carga: { label: "Carga parecida", by: "km", balance: 1, kmtol: "15", zone: 0.1 },
  km: { label: "Menos km no total", by: "km", balance: 0.3, kmtol: "30", zone: 0.1 },
};
function currentPreset() {
  for (const [k, p] of Object.entries(PRESETS)) {
    if ($("balance-by").value === p.by && Math.abs(parseFloat($("balance").value) - p.balance) < 1e-6
      && String($("km-tol").value) === p.kmtol && Math.abs(parseFloat($("zone").value) - p.zone) < 1e-6) return k;
  }
  return "custom";
}
function applyPreset(name) {
  const p = PRESETS[name];
  if (p) { $("balance-by").value = p.by; $("balance").value = p.balance; $("km-tol").value = p.kmtol; $("zone").value = p.zone; }
  $("custom").hidden = name !== "custom";
  document.querySelectorAll('input[name="preset"]').forEach((r) => (r.checked = r.value === name));
  updatePlan();
}
function initPresets() {
  document.querySelectorAll('input[name="preset"]').forEach((r) => r.addEventListener("change", () => { state.fromPrefs = false; applyPreset(r.value); }));
  applyPreset(currentPreset());
}

function updatePlan() {
  crewRender();
  if (typeof Z !== "undefined" && state.cfg) zRenderToday();
  const all = parseDrivers(), d = presentDrivers(), gone = all.length - d.length, home = d.filter((x) => x.start.address || x.start.lat != null).length;
  const by = $("balance-by").value, b = parseFloat($("balance").value), z = parseFloat($("zone").value);
  $("balance-out").textContent = pct(b); $("zone-out").textContent = pct(z);
  $("balance").setAttribute("aria-valuetext", pct(b)); $("zone").setAttribute("aria-valuetext", pct(z));
  $("balance-help").textContent = (kmTolerance() === null && BY_HELP_NO_MARGIN[by]) || BY_HELP[by];
  $("balance-now").textContent = balanceNow(b); $("balance-scale").textContent = balanceScale(by);
  $("zone-now").textContent = zoneNow(z); $("zone-scale").textContent = ZONE_SCALE;
  const tol = toleranceMin(), kt = kmTolerance();
  // Com margem de km, igualar "km" quer dizer: km dentro da faixa, e o tempo igualado dentro dela.
  // O texto do seletor e o da margem dizem a mesma coisa, sem se contradizer.
  if (by === "km" && kt !== null) $("balance-help").textContent = `Com a margem de km preenchida, o km de cada rota só precisa ficar a ±${Math.round(kt * 100)}% da média; dentro dela, o app iguala o tempo.`;
  $("km-tol-help").textContent = kt === null
    ? `Vazio: o app tenta deixar os km parecidos entre os entregadores. Com um valor (ex.: 30), o km só precisa ficar dentro de ±30% da média e ${by === "stops" ? "o tempo e as paradas é que são igualados" : "o tempo é que é igualado"}: o total de km cai, mas os km deixam de ser parecidos.`
    : `Cada rota pode ter km até ${Math.round(kt * 100)}% acima ou abaixo da média sem penalidade.`;
  const preset = PRESETS[document.querySelector('input[name="preset"]:checked')?.value];
  const how = preset ? preset.label : `igualar ${BY_LABEL[by]} · ${pct(b)} · zonas ${pct(z)}${kt !== null ? ` · km ±${Math.round(kt * 100)}%` : ""}`;
  $("adv-summary").textContent = `${how} · folga ${tol} min${state.fromPrefs && !seasoned() ? " · da última vez" : ""}`;
  const tel = d.filter((x) => x.phone).length;
  $("drivers-count").textContent = all.length ? `${d.length} entregador${d.length === 1 ? "" : "es"}${gone ? ` · ${gone} ausente${gone > 1 ? "s" : ""}` : ""}${home ? ` · ${home} ${home > 1 ? "saem" : "sai"} de casa` : ""}${tel ? ` · ${tel} com WhatsApp` : ""}${$("ped-on").checked && state.cfg.pedestrian ? " · mais 1 a pé no Centro" : ""}` : "";
  const stops = state.okCount ? `${state.okCount} entregas` : "entregas";
  const idle = state.okCount && d.length > state.okCount ? d.length - state.okCount : 0;
  $("plan").textContent = !state.okCount ? "Nenhuma entrega localizada ainda: resolva os endereços para revisar."
    : !d.length ? (!zonesAlone() ? noCourierText()
      : `${stops} ${all.length ? "sem ninguém presente" : "sem entregadores definidos"}: cada zona sem entregador vira uma rota própria; o restante, se houver, vira uma rota só.`)
    : `${stops} para ${d.length} entregador${d.length > 1 ? "es" : ""} · ${preset ? preset.label.toLowerCase() : `igualando ${BY_LABEL[by]} (${pct(b)})`} · ${tol} min de folga por entrega.`
      + (idle ? ` Mais entregadores que entregas: ${idle} ficaria${idle > 1 ? "m" : ""} sem rota.` : "");
  $("plan").classList.toggle("warn", !!idle);
  if (typeof Z !== "undefined" && Z.list.length && state.okCount && !zActive().length) $("plan").textContent += " Nenhuma zona marcada para hoje.";
  // sem as zonas, o cadastro ou as zonas de risco não dá para comparar: a tela diz isso, e não que está desatualizado
  const unchecked = Z.failed || C.failed || R.failed;
  if (!$("s3").hidden && (unchecked || isStale())) {
    $("plan").textContent += unchecked ? " Não consegui conferir se as rotas estão atualizadas: recarregue a página."
      : " Você mudou a equipe, as zonas ou os ajustes: as rotas na tela são do cálculo anterior. Recalcule para valer.";
    $("plan").classList.add("warn");
  }
  const bad = typeof zonesIncomplete === "function" ? zonesIncomplete() : [];
  if (bad.length) {
    $("plan").textContent = `A zona "${bad[0]}" ainda não tem entregador${bad.length > 1 ? ` (e mais ${bad.length - 1})` : ""}: escolha quem atende nela ou remova a zona.`;
    $("plan").classList.add("warn");
  }
  $("solve").disabled = (!d.length && !zonesAlone()) || !state.okCount || bad.length > 0 || $("solve").dataset.busy === "1";
  if (typeof zSplitSoon === "function") zSplitSoon();
  if (!$("solve").classList.contains("armed")) $("solve").textContent = state.result ? "Recalcular rotas" : "Calcular rotas";
}
// Dá para calcular sem nenhum presente quando há zona marcada sem ninguém definido e entregador não é exigido.
const zonesAlone = () => typeof Z !== "undefined" && !Z.require && zActive().some((z) => !z.labels.length);
const noCourierText = () => (parseDrivers().length ? "Marque ao menos um entregador presente." : "Informe pelo menos um entregador.");
function addMe() {
  if (!navigator.geolocation) return setStatus("s2status", "Este navegador não oferece localização.", "err");
  navigator.geolocation.getCurrentPosition((p) => {
    const t = $("drivers"), n = parseDrivers().length + 1;
    t.value += `${t.value && !t.value.endsWith("\n") ? "\n" : ""}Entregador ${n}; ${p.coords.latitude.toFixed(6)}, ${p.coords.longitude.toFixed(6)}\n`;
    setStatus("s2status", ""); updatePlan();
  }, () => setStatus("s2status", "Não consegui obter a localização. Verifique a permissão do navegador.", "err"));
}

const calculationError = (msg) => Object.assign(new Error(msg), { calculation: true });
async function awaitResult() {
  for (;;) {
    await sleep(1500);
    const j = await api(`/api/jobs/${state.job}`);
    if (j.state === "erro") throw calculationError(j.error);
    if (j.state === "pronto") break;
  }
  renderResult(await fetchResult());
}

// Pergunta do botão quando recalcular joga fora envios ou impressões; "" = nada a perder.
function recalcQuestion(sent, printed) {
  const got = `${sent} já ${sent > 1 ? "receberam" : "recebeu"}`;
  const open = `${printed} rota${printed > 1 ? "s" : ""} já aberta${printed > 1 ? "s" : ""} para impressão`;
  if (sent && printed) return `Recalcular? ${got} e ${open}`;
  if (sent) return `Recalcular? ${got} a rota atual`;
  return printed ? `Recalcular? ${open}` : "";
}
// Recalcular troca as rotas: as marcações de "copiado" e de impressão deixam de valer. Se houver alguma, pede confirmação.
function disarmSolve() { const b = $("solve"); clearTimeout(b._t); if (b.classList.contains("armed")) { b.classList.remove("armed"); updatePlan(); } }
function solveClick() {
  const b = $("solve"), n = state.sent.filter((s) => s.rota || s.links).length;
  const p = new Set([...state.printed, ...state.reprint]).size, ask = recalcQuestion(n, p);
  if (state.result && ask && !b.classList.contains("armed")) {
    b.classList.add("armed"); b._armedAt = Date.now(); b._t = setTimeout(disarmSolve, 8000);
    b.textContent = ask;
    const [what, marks] = n && p ? ["enviado ou impresso", "de envio e de impressão"] : n ? ["enviado", "de envio"] : ["impresso", "de impressão"];
    announce(`${ask}. Recalcular troca as rotas: o que já foi ${what} deixa de valer e as marcações ${marks} são apagadas. Clique de novo para confirmar (vale por 8 segundos), ou Esc para cancelar.`);
    return;
  }
  if (b.classList.contains("armed") && Date.now() - (b._armedAt || 0) < 600) return;
  clearTimeout(b._t); b.classList.remove("armed");
  solve();
}

// O que o cálculo leva ao servidor. O telefone fica só no navegador: vão nome e partida.
function solveBody() {
  return {
    depot: { address: $("depot").value.trim() }, drivers: presentDrivers().map(({ label, start }) => ({ label, start })), balance: parseFloat($("balance").value),
    balance_by: $("balance-by").value, zone_weight: parseFloat($("zone").value),
    tolerance_seconds: toleranceMin() * 60, km_tolerance: kmTolerance(), traffic: parseFloat($("traffic").value) || 1,
    pedestrian: { enabled: $("ped-on").checked && state.cfg.pedestrian !== false, start: zStartPayload(Z.centro), name: Z.centro.name.trim() },
    zones: zonesPayload(), require_drivers: zActive().length > 0 && Z.require, parity: zActive().length > 0 && Z.parity, side_rules: Z.rules,
  };
}

// ---- cálculo desatualizado: compara o que está na tela com o que foi enviado no último cálculo que deu certo
const CALC_KEY = "distribuidor.calculo.v1";
// Só o que muda as rotas: zona de risco desligada ou vencida não vale, e o nome dela não conta.
function calcSnapshot() {
  const body = solveBody();
  body.depot.address ||= state.cfg.default_depot;   // em branco é o ponto padrão, que volta escrito depois de recarregar
  // quem atende uma zona, as trocas de lado e as zonas de risco não têm ordem: tirar e pôr de volta não é mudança
  body.zones = body.zones.map((z) => ({ ...z, drivers: [...z.drivers].sort((a, b) => a - b) }));
  body.side_rules = sortedByText(body.side_rules);
  const risk = R.list.filter((z) => z.active && !rExpired(z))
    .map((z) => [z.kind, z.poly, z.street, z.bairro, z.num_from, z.num_to, z.side]);
  return JSON.stringify([body, sortedByText(risk)]);
}
const sortedByText = (list) => list.map((x) => [JSON.stringify(x), x]).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([, x]) => x);
function loadCalc() { try { return JSON.parse(sessionStorage.getItem(CALC_KEY)); } catch { return null; } }
function saveCalc(snap) { try { sessionStorage.setItem(CALC_KEY, JSON.stringify({ job: state.job, snap })); } catch {} }
function clearCalc() { try { sessionStorage.removeItem(CALC_KEY); } catch {} }
function isStale() {
  // zonas, cadastro e zonas de risco chegam depois do resultado: antes disso não dá para comparar
  if (!state.result || !Z.ready || !C.ready || !R.ready) return false;
  const last = loadCalc();
  return last?.job === state.job && last.snap !== calcSnapshot();
}

async function solve() {
  if (!presentDrivers().length && !zonesAlone()) return setStatus("s2status", noCourierText(), "err");
  savePrefs(); setStep(2);
  const btn = $("solve"); btn.dataset.busy = "1"; btn.disabled = true; show("s3", false);
  document.body.classList.remove("has-result"); placeGuide();
  const t0 = Date.now();
  // só as rotas a pé e as zonas sem ninguém têm cálculo à parte: o resto é resolvido junto
  const apart = zonesPayload().filter((z) => !z.absent && (z.profile === "pe" || !z.drivers.length)).length;
  const budget = (state.cfg.solver_seconds || 15) + 15 + 10 * apart + Math.round(state.okCount / 50)
    + (state.fromPdf ? Math.round(state.okCount / 5) : 0);   // confere em cada intimação se há lugar para o código
  // O contador muda a cada segundo na tela; o leitor de tela ouve só o início e o fim.
  ["s2status", "empty-busy"].forEach((id) => $(id).setAttribute("aria-live", "off"));
  announce(`Calculando as rotas. Costuma levar até ${budget} segundos.`);
  const tick = () => {
    const msg = `Calculando as rotas… ${Math.round((Date.now() - t0) / 1000)} s (costuma levar até ~${budget} s)`;
    setStatus("s2status", msg); const b = $("empty-busy"); b.hidden = false; b.textContent = msg;
  };
  tick(); const timer = setInterval(tick, 1000);
  try {
    const snap = calcSnapshot();   // o que foi enviado: uma mudança feita durante o cálculo já conta como desatualizado
    await post(`/api/jobs/${state.job}/solve`, solveBody());
    // o servidor aceitou: as marcas do resultado anterior não valem mais (recusado o pedido, continuam valendo), e o
    // retrato já fica guardado, para o aviso valer mesmo se a página recarregar durante o cálculo
    saveCalc(snap); clearSent(); clearPrinted(); state.sent = []; state.printed = []; state.reprint = []; newRound();
    try {   // lembra com qual predefinição este cálculo foi feito (para o veredito e para um recarregamento)
      const m = JSON.parse(sessionStorage.getItem(PRESET_KEY) || "{}");
      m[state.job] = document.querySelector('input[name="preset"]:checked')?.value || "custom";
      sessionStorage.setItem(PRESET_KEY, JSON.stringify(m));
    } catch {}
    await awaitResult();
    setStatus("s2status", "");
    announce("Rotas prontas");
  } catch (e) { $("s2status").removeAttribute("aria-live"); setStatus("s2status", e.message, "err"); announce(e.message); }
  finally {
    clearInterval(timer); $("empty-busy").hidden = true; btn.dataset.busy = ""; updatePlan();
    ["s2status", "empty-busy"].forEach((id) => $(id).removeAttribute("aria-live"));
  }
}

// ---- "Quem leva?": o nome vai ao servidor; o telefone fica só no navegador, guardado pelo nome de quem o tem.
// Nas rotas criadas sem entregador, o nome volta a valer ao recalcular a mesma lista.
const WHO_KEY = "distribuidor.quem.v1";
const PHONES_KEY = "distribuidor.quem.telefones.v1";
function loadPhones() { try { return JSON.parse(sessionStorage.getItem(PHONES_KEY)) || {}; } catch { return {}; } }
function savePhones(p) { try { sessionStorage.setItem(PHONES_KEY, JSON.stringify(p)); } catch {} }
function loadWho() { try { return JSON.parse(sessionStorage.getItem(WHO_KEY)) || {}; } catch { return {}; } }
function saveWho(w) { try { sessionStorage.setItem(WHO_KEY, JSON.stringify(w)); } catch {} }
function clearWho() { try { sessionStorage.removeItem(WHO_KEY); sessionStorage.removeItem(PHONES_KEY); } catch {} }
const routeName = (d) => d.route_name || d.label;
async function fetchResult() {
  let r = await api(`/api/jobs/${state.job}/result`);
  const who = loadWho(), pend = r.drivers.filter((d) => d.assignable && d.unassigned && who[routeName(d)]);
  for (const d of pend) await post(`/api/jobs/${state.job}/quem`, { driver: d.index, name: who[routeName(d)].name }).catch(() => {});
  if (pend.length) r = await api(`/api/jobs/${state.job}/result`);
  return r;
}
function whoForm(d) {
  const id = `who-${d.index}`, shown = (d.courier && state.phones?.[d.label]) || "";   // o telefone é o do nome no campo
  const input = el("input", { id, type: "text", maxlength: "80", placeholder: "Nome; telefone (opcional)", autocomplete: "off" });
  input.value = [d.courier, shown].filter(Boolean).join("; ");
  Object.assign(input.dataset, { route: d.route, shown: input.value });
  const err = el("span", { class: "err", role: "alert", hidden: "" });
  const done = el("p", { class: "hint", hidden: "" });
  const form = el("form", { class: "whoform" }, el("label", { for: id }, "Quem leva?"), input, el("button", { type: "submit", class: "ghost" }, "Definir"), err, done,
    // o trajeto não é recalculado: se saía da casa de quem estava na lista, continua saindo de lá
    ...(d.own_start && d.route_name && crewKey(d.label) !== crewKey(d.route_name) ? [el("p", { class: "hint" }, `O trajeto continua partindo da casa de ${d.route_name}.`)] : []));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const [first, ...rest] = input.value.split(";").map((s) => s.trim());
    const name = first.split(/\s+/).join(" "), phone = rest.find((p) => phoneOf(p)) || "";   // o nome como o servidor grava
    let now;
    const round = state.round;
    try { now = await post(`/api/jobs/${state.job}/quem`, { driver: d.index, name }); }
    catch (x) { err.textContent = x.message; err.hidden = false; return; }
    if (state.round !== round) return;   // a lista ou o cálculo já é outro
    if (d.assignable) {
      const who = loadWho();
      if (name) who[routeName(d)] = { name }; else delete who[routeName(d)];
      saveWho(who);
    }
    // só o telefone digitado agora: o que veio preenchido é de quem estava antes e não passa para o nome novo
    if (name && phoneOf(phone) !== phoneOf(shown)) {
      const typed = loadPhones(), list = listPhones()[name] || "";
      if (phone && phoneOf(phone) !== list) typed[name] = { phone, over: list };
      else if (phone || crewKey(name) === crewKey(d.courier)) delete typed[name];   // apagado de propósito, ou o da lista
      savePhones(typed);
    }
    let r = null;
    try { r = await fetchResult(); } catch {}
    if (state.round !== round) return;
    if (r) {
      const drafts = whoDrafts(d.route);
      renderResult(r, { keepScroll: true });
      restoreDrafts(drafts);
    }
    // outra pessoa na rota: quem entrou não recebeu nada, então a rota dela volta para a fila de envio
    const swapped = crewKey(now.courier) !== crewKey(d.courier), at = state.result.drivers.findIndex((x) => x.index === d.index);
    const undone = swapped && !!(state.sent[at]?.rota || state.sent[at]?.links);
    if (undone) state.sent[at] = { rota: false, links: false };
    saveSent(); state.sent.forEach((_, i) => refreshSent(i)); updateSendbar();
    if (!r) return tellUnread();
    const unsent = undone ? `A marca de envio da rota ${now.route} foi desfeita${now.courier ? `: envie para ${now.courier}` : ""}.` : "";
    if (unsent) $("sent-last").textContent = unsent;
    const cover = swapped && state.result.has_pages    // sem PDF não há capa nem envelope
      ? `Mudaram só a capa e a folha da rota ${now.route}. Os envelopes continuam valendo.` : "";
    const sheet = swapped && !state.result.has_pages && [...state.printed, ...state.reprint].includes(now.route)
      ? `A folha da rota ${now.route} mudou: imprima de novo.` : "";
    const note = [cover, sheet, unsent].filter(Boolean).join(" ");
    const line = $(id)?.form.querySelector("p.hint");
    if (line && note) { line.textContent = note; line.hidden = false; }
    announce(`${now.courier ? `${now.courier} leva a Rota ${now.route}` : `Rota ${now.route} voltou a ficar sem entregador`}. ${note}`);
    $(id)?.focus({ preventScroll: true });
  });
  return form;
}

// Nomes digitados e ainda não confirmados em outras rotas sobrevivem ao redesenho de uma troca (por rota, não por nome).
const whoInputs = () => [...document.querySelectorAll(".whoform input")];
const whoDrafts = (except) => new Map(whoInputs().filter((x) => x.dataset.route !== except && x.value !== x.dataset.shown).map((x) => [x.dataset.route, x.value]));
const restoreDrafts = (drafts) => whoInputs().forEach((x) => { if (drafts.has(x.dataset.route)) x.value = drafts.get(x.dataset.route); });

// ------------------------------------------------------------------ etapa 3: resultado
const SEP = "\n\n———\n\n";
// Mensagem 1: a rota (paradas na ordem). Mensagem 2: só os links do Maps. Enviadas em sequência.
function routeText(d, depotAddr) {
  const lines = [`*Rota ${d.route} — ${d.label}* — ${d.count} paradas, ${d.deliveries} entregas (~${fmtMin(d.total_min)}, ~${Math.round(d.km)} km)`, ""];
  const one = (x) => `${x.name} — ${addrText(x)}${x.code ? ` [${x.code}]` : ""}`;
  d.stops.forEach((s) => {
    if (s.n_deliveries > 1) { lines.push(`${s.order}. ${s.n_deliveries} entregas neste endereço:`); s.deliveries.forEach((x) => lines.push(`   • ${one(x)}`)); }
    else lines.push(`${s.order}. ${one(s)}`);
  });
  lines.push("", d.mode === "pe" ? "A rota termina na última entrega." : `Chegada: ${depotAddr || "ponto de chegada"}`, "", "Os links do Maps seguem na próxima mensagem.");
  return lines.join("\n");
}
function linksText(d) {
  const lines = [`*Rota ${d.route} — ${d.label}* — links do Maps`, "Abra na ordem: o 1º parte da sua localização atual e cada seguinte começa onde o anterior terminou.", ""];
  d.links.forEach((l, i) => lines.push(`Trecho ${i + 1} (${l.first > l.last ? "última parada" : `paradas ${l.first}–${l.last}`}${l.ends_at_depot ? " → chegada" : ""}):`, l.url, ""));
  return lines.join("\n").trim();
}

// ---- cópia com estado persistente: o ✓ fica até recalcular, para o operador saber o que já mandou
async function copyText(text, what = "Texto copiado", onPasted = null) {
  try { await navigator.clipboard.writeText(text); announce(what); return true; }
  catch { showCopyFallback(text, onPasted); return false; }
}
// Sem acesso à área de transferência (ex.: o app aberto por IP na rede), o texto vai para um diálogo. "Já colei e
// enviei" marca como enviado, como se a cópia tivesse funcionado; fechar de outro jeito não marca nada.
function showCopyFallback(text, onPasted) {
  const dlg = $("copy-fallback"), ta = $("copy-fallback-text");
  dlg._onPasted = onPasted || null; $("cf-done").hidden = !onPasted;
  ta.value = text; dlg.showModal(); ta.focus(); ta.select();
}
function markCopied(btn, label) {
  btn.classList.add("done");
  btn.replaceChildren(icon("check"), " ", label, ...(btn.dataset.who ? [el("span", { class: "sr" }, ` de ${btn.dataset.who}`)] : []));
}
function unmarkCopied(btn, label, ico = "copy") {
  btn.classList.remove("done");
  btn.replaceChildren(icon(ico), " ", label, el("span", { class: "sr" }, ` de ${btn.dataset.who}`));
}
// Rótulos dependem de haver telefone: "WhatsApp: rota" abre a conversa; "Copiar rota" só copia.
function refreshSent(i) {
  const row = document.querySelector(`.driver[data-i="${i}"]`); if (!row) return;
  const st = state.sent[i], chip = row.querySelector(".chip.sent"), wa = !!state.phones?.[state.result.drivers[i].label];
  const ms = row.querySelector(".mark-sent");
  if (ms) ms.replaceChildren(icon("check"), st.rota && st.links ? " Desmarcar envio" : " Marcar como enviado, sem copiar");
  st.rota ? markCopied(row.querySelector(".copy-rota"), wa ? "Rota aberta" : "Rota copiada")
    : unmarkCopied(row.querySelector(".copy-rota"), wa ? "WhatsApp: rota" : "Copiar rota", wa ? "chat" : "copy");
  st.links ? markCopied(row.querySelector(".copy-links"), wa ? "Links abertos" : "Links copiados")
    : unmarkCopied(row.querySelector(".copy-links"), wa ? "WhatsApp: links" : "Copiar links", wa ? "chat" : "copy");
  chip.hidden = !(st.rota && st.links);
}

// ---- marcações de "copiado" sobrevivem a um recarregamento (só nesta aba; somem ao apagar ou recalcular)
const SENT_KEY = "distribuidor.copiados.v1";
const PRESET_KEY = "distribuidor.predefinicao.v1";
const resultSig = (r) => [state.job, r.deliveries, r.total_min, ...r.drivers.map((d) => d.stops[0]?.id ?? "")].join("|");
// Cada marca é guardada com o conteúdo que cada rota tinha quando foi feita (as entregas, na ordem). Ao redesenhar ou
// recarregar, a rota que mudou perde a marca de envio, e a impressa passa a "imprimir de novo": vale para o "Mover
// para…" mesmo que a leitura do resultado falhe ou a página recarregue no meio, sem regravar nada na hora de mover.
const routeSig = (d) => d.stops.flatMap((s) => s.deliveries.map((x) => x.id)).join(",");
const routeSigs = (r) => Object.fromEntries(r.drivers.map((d) => [d.route, routeSig(d)]));
const changedSince = (mark, d) => mark?.routes?.[d.route] !== undefined && mark.routes[d.route] !== routeSig(d);
function saveMark(key, data) { try { sessionStorage.setItem(key, JSON.stringify({ job: state.job, routes: routeSigs(state.result), ...data })); } catch {} }
// Registro com `sig` e sem `routes` é o da versão anterior.
function storedMark(key) {
  try {
    const s = JSON.parse(sessionStorage.getItem(key));
    if (s && (s.routes ? s.job === state.job : s.sig === state.sig)) return s;
  } catch {}
  return null;
}
function saveSent() { saveMark(SENT_KEY, { sent: state.sent }); }
function loadSent(r, mark) {
  if (!Array.isArray(mark?.sent) || mark.sent.length !== r.drivers.length) return null;
  return r.drivers.map((d, i) => (changedSince(mark, d) ? { rota: false, links: false } : { rota: !!mark.sent[i]?.rota, links: !!mark.sent[i]?.links }));
}
function clearSent() { try { sessionStorage.removeItem(SENT_KEY); } catch {} }

// ---- marcas de impressão, por código de rota (duas rotas podem ter o mesmo nome); mesma assinatura das de envio.
// `printed`: aberta para impressão. `reprint`: mudou depois de aberta, e o papel antigo ainda existe.
const PRINTED_KEY = "distribuidor.impressas.v1";
function savePrinted() { saveMark(PRINTED_KEY, { printed: state.printed, reprint: state.reprint }); }
function loadPrinted(r, mark) {
  const codes = r.drivers.map((d) => d.route), list = (v) => (Array.isArray(v) ? v.filter((c) => codes.includes(c)) : []);
  const changed = r.drivers.filter((d) => changedSince(mark, d)).map((d) => d.route), printed = list(mark?.printed);
  return { printed: printed.filter((c) => !changed.includes(c)),
    reprint: [...new Set([...list(mark?.reprint), ...printed.filter((c) => changed.includes(c))])] };
}
function clearPrinted() { try { sessionStorage.removeItem(PRINTED_KEY); } catch {} }
function refreshPrinted() {
  document.querySelectorAll(".driver").forEach((row) => {
    const code = state.result.drivers[+row.dataset.i].route, again = state.reprint.includes(code);
    row.querySelector(".chip.reprint").hidden = !again;
    row.querySelector(".chip.printed").hidden = again || !state.printed.includes(code);
  });
}
// Rotas marcadas só pelo clique no PDF, antes de se saber se têm página nele.
const tentative = new Set();
// Outro cálculo ou outra lista: uma resposta pedida antes não muda mais nada.
function newRound() { state.round++; tentative.clear(); }
// `replaced`: rotas cujo papel antigo o novo substitui, e que deixam de esperar reimpressão.
function markPrinted(codes, replaced = []) {
  codes.forEach((c) => tentative.delete(c));
  state.printed = [...new Set([...state.printed, ...codes])];
  state.reprint = state.reprint.filter((c) => !replaced.includes(c));
  savePrinted(); refreshPrinted();
}
const pagedStops = async (job) => new Set((await api(`/api/jobs/${job}/stops`)).filter((s) => s.pages.length).map((s) => s.id));
// Códigos das rotas que têm alguma intimação com página no PDF: só essas saem na impressão.
const routesWithPages = (drivers, paged) => drivers.filter((d) => d.stops.some((s) => s.deliveries.some((x) => paged.has(x.id)))).map((d) => d.route);
// `query` é o data-pdf do link: "driver=N" (uma rota) ou "" (todas).
async function markPdf(query) {
  const job = state.job, round = state.round, only = new URLSearchParams(query).get("driver");
  const list = state.result.drivers.filter((d) => only === null || d.index === +only);
  const codes = list.map((d) => d.route), clicked = routeSigs(state.result);
  // o clique já conta como aberta (o Recalcular pergunta por ela); a resposta do servidor só ajusta
  codes.filter((c) => !state.printed.includes(c) && !state.reprint.includes(c)).forEach((c) => tentative.add(c));
  state.printed = [...new Set([...state.printed, ...codes])];
  savePrinted(); refreshPrinted();
  let paged;
  // sem resposta, ficam abertas e o "imprimir de novo" continua: melhor avisar a mais
  try { paged = routesWithPages(list, await pagedStops(job)); } catch { codes.forEach((c) => tentative.delete(c)); return; }
  if (state.round !== round || !state.result) return;
  const none = codes.filter((c) => !paged.includes(c) && tentative.delete(c));   // sem página: não saiu papel dela
  codes.forEach((c) => tentative.delete(c));   // respondido o clique, nenhuma rota dele fica em dúvida
  state.printed = state.printed.filter((c) => !none.includes(c));
  state.reprint = state.reprint.filter((c) => !none.includes(c));
  // rota que mudou depois do clique: o papel é o antigo, e o redesenho já a pôs em "imprimir de novo"
  const now = routeSigs(state.result), same = paged.filter((c) => now[c] === clicked[c]);
  markPrinted(same, same);
}
// A folha nova não substitui envelope antigo: só tira o "imprimir de novo" de rota sem nenhuma página no PDF.
async function sheetPrinted(list) {
  markPrinted(list.map((d) => d.route));
  const job = state.job, round = state.round, clicked = routeSigs(state.result);
  const pending = list.filter((d) => state.reprint.includes(d.route));
  if (!pending.length) return;
  let paged = [];
  if (state.result.has_pages) { try { paged = routesWithPages(pending, await pagedStops(job)); } catch { return; } }
  if (state.round !== round || !state.result) return;
  const now = routeSigs(state.result);
  markPrinted([], pending.map((d) => d.route).filter((c) => !paged.includes(c) && now[c] === clicked[c]));
}
function onPdfClick(e) {
  const a = e.target.closest?.("a[data-pdf]");
  if (a && e.button < 2 && a.getAttribute("aria-disabled") !== "true") markPdf(a.dataset.pdf);   // travado não abre nada
}

const KIND = { rota: ["Rota", "copiada"], links: ["Links", "copiados"] };
function showLastCopy(i, kind) {
  const who = state.result.drivers[i].label, [what, done] = KIND[kind];
  state.lastCopy = { i, kind };
  const msg = state.phones?.[who]
    ? ` ${what} de ${who} aberta no WhatsApp: confira e toque em enviar. Se o texto chegar cortado, cole (também foi copiado). `
    : ` ${what} de ${who} ${done}. Cole na conversa de ${who}. `;
  $("sent-last").replaceChildren(icon("check"), msg, el("button", { class: "link", onclick: undoLastCopy }, "Desfazer"));
}
function undoLastCopy() {
  const lc = state.lastCopy; if (!lc) return;
  state.sent[lc.i][lc.kind] = false; state.lastCopy = null;
  refreshSent(lc.i); updateSendbar(); saveSent();
  $("sent-last").textContent = `Marcação desfeita: ${KIND[lc.kind][0].toLowerCase()} de ${state.result.drivers[lc.i].label} volta para a fila.`;
  announce($("sent-last").textContent);
}
// Com telefone: abre a conversa do entregador no WhatsApp já com a mensagem (e copia também, caso o
// WhatsApp corte um texto longo). Sem telefone: só copia, para colar.
function markSent(i, kind) {
  state.sentOneByOne = true;
  state.sent[i][kind] = true; refreshSent(i); updateSendbar(); saveSent(); showLastCopy(i, kind);
}
// Marca (ou desmarca) rota e links de um entregador como enviados sem copiar nada: para quem já mandou por outro
// meio, ou para pular quem não responde sem travar a fila.
function toggleSent(i) {
  const st = state.sent[i], was = st.rota && st.links, who = state.result.drivers[i].label;
  st.rota = st.links = !was; state.lastCopy = null;
  refreshSent(i); updateSendbar(); saveSent();
  $("sent-last").textContent = was ? `Envio de ${who} desmarcado: volta para a fila.` : `${who} marcado como enviado, sem copiar.`;
  announce($("sent-last").textContent);
}
async function copyKind(i, kind) {
  const [what, done] = KIND[kind], who = state.result.drivers[i].label, phone = state.phones?.[who], text = state.texts[i][kind];
  if (phone) {
    window.open(waUrl(phone, text), "_blank", "noopener");   // dentro do clique: o navegador não bloqueia
    try { await navigator.clipboard.writeText(text); } catch {}
    announce(`${what} de ${who} aberta no WhatsApp`);
  } else if (!(await copyText(text, `${what} de ${who} ${done}`, () => markSent(i, kind)))) return;
  markSent(i, kind);
}
// "Copiar todas" serve para mandar tudo de uma vez (ex.: num grupo). Marca todos, mas dá para desfazer:
// se o texto não chegou a ser colado, as marcações voltam como estavam.
async function copyAll(kind, btn, doneLabel) {
  $("bulk").open = false;
  if (!(await copyText(state.texts.map((t) => t[kind]).join(SEP), doneLabel, () => applyCopyAll(kind, btn, doneLabel)))) return;
  applyCopyAll(kind, btn, doneLabel);
}
function applyCopyAll(kind, btn, doneLabel) {
  const before = state.sent.map((st) => st[kind]);
  state.sent.forEach((st, i) => { st[kind] = true; refreshSent(i); });
  markCopied(btn, doneLabel); updateSendbar(); saveSent();
  state.lastCopy = null;
  $("sent-last").replaceChildren(icon("check"), ` ${doneLabel}: ${KIND[kind][0].toLowerCase()} de todos os entregadores numa mensagem só, e todos marcados. `,
    el("button", { class: "link", onclick: () => {
      state.sent.forEach((st, i) => { st[kind] = before[i]; refreshSent(i); });
      btn.classList.remove("done"); btn.replaceChildren(icon("copy"), " ", btn.id === "copy-all-routes" ? "Copiar todas as rotas" : "Copiar todos os links");
      updateSendbar(); saveSent();
      $("sent-last").textContent = "Marcações desfeitas: a fila voltou como estava.";
      announce($("sent-last").textContent);
    } }, "Desfazer"));
}

// ---- impressão: lista completa, sem blocos de 10
// Sai de casa (endereço ou coordenadas próprias) em vez do ponto padrão?
const ownStart = (d, r) => !!d.start.address || Math.hypot(d.start.lat - r.depot.lat, d.start.lon - r.depot.lon) > 1e-5;
// PDFs das intimações: o número do envelope vai junto, a não ser que o operador desmarque (lembrado neste navegador).
const NUM_KEY = "distribuidor.numerar.v1";
function pdfHref(query) {
  const q = [query, $("numerar").checked ? "" : "numerar=0"].filter(Boolean).join("&");
  return `/api/jobs/${state.job}/paginas.pdf${q ? `?${q}` : ""}`;
}
function numInit() {
  try { $("numerar").checked = localStorage.getItem(NUM_KEY) !== "0"; } catch {}
  $("numerar").addEventListener("change", () => {
    try { localStorage.setItem(NUM_KEY, $("numerar").checked ? "1" : "0"); } catch {}
    paintPrintLock();
    announce($("numerar").checked ? "PDFs com o número nos envelopes" : "PDFs sem número nos envelopes");
  });
}
// Posição no maço (N/total da rota), a mesma que sai no envelope.
const seqTag = (x) => el("span", { class: "seq", title: "Número do envelope nesta rota" }, x.seq || "");
function sheetFor(d, r) {
  const today = new Date().toLocaleDateString("pt-BR");
  const bodies = d.stops.map((s) => el("tbody", {}, ...s.deliveries.map((x, k) => el("tr", {},
    k === 0 ? el("td", { class: "c-n", rowspan: String(s.deliveries.length) }, String(s.order)) : "",
    el("td", { class: "c-seq" }, x.seq || ""), el("td", {}, x.name), el("td", {}, addrText(x)), el("td", {}, x.code),
    k === 0 ? el("td", { class: "c-eta", rowspan: String(s.deliveries.length) }, fmtMin(s.eta_min)) : "",
    el("td", { class: "c-ok" }, el("span", { class: "box" }))))));
  return el("section", { class: "sheet" },
    el("h1", {}, `Rota ${d.route} — ${d.label}`),
    el("p", { class: "meta" }, `${today} · ${d.count} paradas · ${d.deliveries} entregas · ~${fmtMin(d.total_min)} · ~${Math.round(d.km)} km`),
    el("p", { class: "meta" }, d.mode === "pe"
      ? `A pé · Partida: ${d.start.address || `${d.start.lat.toFixed(5)}, ${d.start.lon.toFixed(5)}`} · Termina na última entrega`
      : ownStart(d, r)
      ? `Partida: ${d.start.address || `${d.start.lat.toFixed(5)}, ${d.start.lon.toFixed(5)}`} · Chegada: ${r.depot.address || "ponto padrão"}`
      : `Partida e chegada: ${r.depot.address || "ponto padrão"}`),
    el("table", {}, el("thead", {}, el("tr", {}, ...["#", "Nº", "Nome", "Endereço", "Rastreio", "Chega em", "Entregue"].map((h) => el("th", {}, h)))), ...bodies),
    el("p", { class: "foot" }, "Tempos e km são estimativas. “Chega em” conta desde a saída."));
}
// Resumo do dia para quem gerencia: totais e uma linha por entregador. Sem nomes de clientes nem endereços.
function summarySheet(r) {
  const today = new Date().toLocaleDateString("pt-BR"), dr = r.drivers, all = dr.flatMap((d) => d.stops);
  const eq = dr.filter((d) => d.balanced);
  const sum = (a) => a.reduce((x, y) => x + y, 0), approx = all.filter((s) => s.precision === "aproximado").length;
  const fr = (a, f) => !a.length ? "–" : (Math.min(...a) === Math.max(...a) ? f(a[0]) : `${f(Math.min(...a))}–${f(Math.max(...a))}`);
  const line = (k, v) => el("tr", {}, el("th", {}, k), el("td", {}, v));
  return el("section", { class: "sheet" },
    el("h1", {}, `Resumo do dia — ${today}`),
    el("p", { class: "meta" }, `${dr.length} rotas · ${r.deliveries} entregas em ${sum(dr.map((d) => d.count))} paradas`),
    el("table", { class: "kv" }, el("tbody", {},
      line("Km somados", `${Math.round(sum(dr.map((d) => d.km)))} km`),
      line("Tempo somado de todas as rotas", fmtMin(sum(dr.map((d) => d.total_min)))),
      line("Rotas de moto da divisão", `${eq.length}: entregas ${fr(eq.map((d) => d.deliveries), String)} · tempo ${fr(eq.map((d) => d.total_min), fmtMin)} · km ${fr(eq.map((d) => d.km), Math.round)}`),
      ...(r.zones || []).map((z) => line(`Zona ${z.name}`, `${zoneCount(z.deliveries)} · ${z.unassigned ? "sem entregador definido" : `${z.drivers.length} entregador${z.drivers.length === 1 ? "" : "es"}`} · ${z.profile === "pe" ? "a pé" : "moto"}`)),
      ...(dr.some((d) => d.mode === "pe" && !d.group) ? [line("Entregador a pé (Centro)", `${dr.find((d) => d.mode === "pe" && !d.group).deliveries} entregas`)] : []),
      line("Posições aproximadas", `${approx} de ${all.length} paradas (só a rua foi localizada)`),
      line("Entregas de fora das rotas", `${r.unrouted.length} para revisar`),
      ...(r.risk?.out || r.risk?.included ? [line("Zona de risco", `${r.risk.out} fora do dia${r.risk.included ? ` · ${r.risk.included} incluída${r.risk.included > 1 ? "s" : ""} só hoje` : ""}`)] : []),
      ...(r.manual_moves ? [line("Paradas movidas à mão", String(r.manual_moves))] : []),
      line("Como foi calculado", `${r.matrix.startsWith("estimativa") ? "tempos e km estimados em linha reta" : "tempos e km pelas ruas"}${(r.traffic || 1) > 1 ? `, deslocamento com +${Math.round((r.traffic - 1) * 100)}% de trânsito` : ""} · folga de ${Math.round((r.tolerance_seconds ?? 0) / 60)} min por entrega`))),
    el("table", {}, el("thead", {}, el("tr", {}, ...["Rota", "Entregador", "Zona", "Paradas", "Entregas", "Tempo", "Km"].map((h) => el("th", {}, h)))),
      el("tbody", {}, ...dr.map((d) => el("tr", {}, el("td", { class: "c-n" }, d.route), el("td", {}, d.label),
        el("td", {}, d.group || (d.mode === "pe" ? "A pé" : d.zones[0]?.name || "–")), el("td", {}, String(d.count)), el("td", {}, String(d.deliveries)), el("td", {}, fmtMin(d.total_min)), el("td", {}, `${Math.round(d.km)}`))))),
    el("p", { class: "foot" }, "Tempos e km são estimativas, sem trânsito em tempo real. Este resumo não traz nomes nem endereços de clientes."));
}
function printSheets(list, title) {
  sheetPrinted(list);
  printNodes(list.map((d) => sheetFor(d, state.result)), title);
}
function printNodes(nodes, title) {
  const area = $("print-area"), oldTitle = document.title;
  area.replaceChildren(...nodes);
  document.title = title;
  const done = () => {
    area.replaceChildren(); document.title = oldTitle; window.removeEventListener("afterprint", done);
    if (state.map) setTimeout(() => state.map.invalidateSize(), 50);   // o mapa some durante a impressão
  };
  window.addEventListener("afterprint", done);
  window.print();
}

// Veredito desigual: diz quem destoa no critério mais desigual e oferece o próximo passo, em vez de só alertar.
function outliers(dr, spreads, kmCounts, usedPreset) {
  const crit = [["tempo", (d) => d.total_min, fmtMin], ...(kmCounts ? [["km", (d) => d.km, (v) => `${Math.round(v)} km`]] : [])]
    .sort((a, b) => spreads[b[0]] - spreads[a[0]])[0];
  const [, val, fmt] = crit;
  const idx = dr.map((_, i) => i).filter((i) => dr[i].count);
  const hi = idx.reduce((a, i) => (val(dr[i]) > val(dr[a]) ? i : a), idx[0]);
  const lo = idx.reduce((a, i) => (val(dr[i]) < val(dr[a]) ? i : a), idx[0]);
  if (hi === lo) return null;   // só uma rota com entregas (ou todas iguais nisto): não há quem comparar
  const who = (i) => el("button", { class: "link", onclick: () => focusRoute(state.result.drivers.indexOf(dr[i])), "aria-label": `Destacar a rota de ${dr[i].label} no mapa` }, dr[i].label);
  const p = el("p", { class: "outliers" }, "Mais carregado: ", who(hi), ` (${fmt(val(dr[hi]))}) · mais leve: `, who(lo), ` (${fmt(val(dr[lo]))}).`);
  if (usedPreset && usedPreset !== "carga") {
    // com mensagens já enviadas, o botão Calcular pede confirmação: leva a pessoa até ele
    p.append(" ", el("button", { class: "link", onclick: () => { applyPreset("carga"); state.fromPrefs = false; $("calcbar").scrollIntoView({ behavior: "smooth", block: "nearest" }); solveClick(); } }, "Recalcular com carga parecida"));
  } else {
    p.append(" Escolha um nome para ver a rota no mapa.");
  }
  return p;
}
// Destaca uma rota (como a legenda) e leva o mapa à vista.
function focusRoute(i) {
  const b = $("map-legend").querySelectorAll(".lg")[i];
  if (b && b.getAttribute("aria-pressed") !== "true") b.click();
  $("s3-map").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

const range = (a) => !a.length ? "–" : (Math.min(...a) === Math.max(...a) ? `${Math.min(...a)}` : `${Math.min(...a)}–${Math.max(...a)}`);
const CRIT = { stops: "paradas", time: "tempo de rota", km: "km rodados" };

function renderResult(r, opts = {}) {
  show("s3"); setStep(3);
  const n = r.drivers.length, dr = r.drivers, by = r.balance_by || "stops";
  // Faixas, veredito e barras comparam as rotas de moto da divisão (com ou sem zona). Ficam de fora as rotas a pé,
  // as de zona sem entregador e a sobra sem nenhuma moto.
  const eq = dr.filter((d) => d.balanced), walker = dr.find((d) => d.mode === "pe" && !d.group);
  const zones = r.zones || [];
  const counts = eq.map((d) => d.count), times = eq.map((d) => d.total_min), kms = eq.map((d) => d.km);
  const total = dr.reduce((a, d) => a + d.count, 0), all = dr.flatMap((d) => d.stops);   // paradas de todas as rotas
  const approxN = all.filter((s) => s.precision === "aproximado").length, mostApprox = all.length && approxN / all.length > 0.5;
  const estimated = r.matrix.startsWith("estimativa");
  const metric = (d) => (by === "km" ? d.km : by === "stops" ? d.count : d.total_min);
  const eqm = eq.map(metric), mx = eqm.length ? Math.max(...eqm) : 0, mn = eqm.length ? Math.min(...eqm) : 0;
  const diff = mx ? Math.round(((mx - mn) / mx) * 100) : 0;
  const dsp = (arr) => { if (!arr.length) return 0; const m = Math.max(...arr), l = Math.min(...arr); return m ? Math.round(((m - l) / m) * 100) : 0; };
  const spreads = { km: dsp(kms), tempo: dsp(times) };
  // Com margem de km, o km só pesa no veredito quando alguma rota saiu da faixa (o servidor diz quais); sem margem,
  // pesa sempre. O número de entregas é só informativo.
  const kt = r.km_tolerance, kmCounts = !kt || r.out_of_band.length > 0;
  const worst = Math.max(spreads.tempo, kmCounts ? spreads.km : 0);
  const usedPreset = (() => { try { return JSON.parse(sessionStorage.getItem(PRESET_KEY))?.[state.job] || null; } catch { return null; } })();
  // A cor segue o pior critério: nada de verde ao lado de "fora da faixa" ou de zona pesada.
  const heavy = zones.some((z) => z.profile !== "pe" && z.warning);
  // com rota fora da faixa, nada de dizer que há equilíbrio: a frase fala do km
  const band = r.out_of_band.length ? `com km fora da faixa de ±${Math.round(kt * 100)}%` : "";
  const verdictWord = heavy ? `desiguais por causa de zona pesada${band && `, ${band}`}`
    : band || (worst <= 15 ? "bem equilibradas" : worst <= 30 ? "razoavelmente equilibradas" : "bem desiguais");
  const verdictKind = heavy || worst > 30 || r.out_of_band.length ? "warn" : "ok";

  const notes = [
    `Tempos e km ${estimated ? "estimados em linha reta (sem as ruas)" : "calculados pelas ruas"}`,
    `tempos com ${Math.round((r.tolerance_seconds ?? 0) / 60)} min de folga por entrega`,
    ...((r.traffic || 1) > 1 ? [`deslocamento das motos com +${Math.round((r.traffic - 1) * 100)}% de trânsito`] : []),
    `${pct(r.zone_purity)} das paradas ficam na zona principal do entregador`,
  ];
  const leftover = dr.find((d) => d.leftover);   // sobra sem nenhuma moto
  const apart = dr.filter((d) => !d.balanced), outside = apart.length;
  const zoneApart = apart.filter((d) => d.group && d !== leftover).length;
  // rota de zona criada sem entregador que já ganhou nome em "Quem leva?" deixa de ser "sem entregador"
  const onFoot = apart.filter((d) => d.mode === "pe").length;
  const own = apart.filter((d) => d.mode !== "pe" && d.assignable && d !== leftover);
  const noOne = own.filter((d) => d.unassigned).length, named = own.length - noOne;
  const why = [...(onFoot ? [onFoot > 1 ? "as rotas a pé" : "a rota a pé"] : []),
    ...(noOne ? [noOne > 1 ? "as zonas sem entregador" : "a zona sem entregador"] : []),
    ...(named ? [named > 1 ? "as rotas de zona calculadas em separado" : "a rota de zona calculada em separado"] : [])];
  const whyApart = why.length > 1 ? `${why.slice(0, -1).join(", ")} e ${why.at(-1)}` : why[0];
  const outsideDriver = (d) => !d.balanced;
  const plate = (d) => el("span", { class: "swatch mini", style: `background:${color(dr.indexOf(d))}`, title: d.label }, d.route);
  const multi = all.filter((s) => s.n_deliveries > 1).length;
  if (multi) notes.push(`${multi} paradas reúnem várias entregas no mesmo endereço (casa ou condomínio)`);
  if (zones.length) notes.push(zones.length > 1 ? `${zones.length} zonas hoje: as entregas de cada uma ficam com os entregadores dela` : "1 zona hoje: as entregas dela ficam com os entregadores dela");
  if (r.sides?.length) notes.push(`${r.sides.length} lado${r.sides.length > 1 ? "s" : ""} de rua nas divisas ${r.sides.length > 1 ? "foram juntados" : "foi juntado"} numa zona só (par ou ímpar)`);
  if (walker) notes.push("as entregas da zona do Centro (contorno tracejado no mapa) vão para o entregador a pé, que não entra no equilíbrio");
  if (mostApprox) notes.push(`${approxN} de ${all.length} posições são aproximadas (só a rua foi localizada; a ordem das paradas continua valendo)`);
  const fmtRange = (a, f) => !a.length ? "–" : (Math.min(...a) === Math.max(...a) ? f(a[0]) : `${f(Math.min(...a))}–${f(Math.max(...a))}`);
  const reviewBtn = el("button", { class: "link", onclick: () => $("review-card").scrollIntoView({ behavior: "smooth", block: "start" }) }, "Revisar endereços");
  $("summary").replaceChildren(
    el("p", { class: "headline" }, `${n} rota${n > 1 ? "s" : ""} pront${n > 1 ? "as" : "a"}`
      + (outside ? ` (${[...(eq.length ? [`${eq.length} de moto na divisão`] : []), ...(zoneApart ? [`${zoneApart} de zona à parte`] : []), ...(leftover ? ["1 fora das zonas"] : []), ...(walker ? ["1 a pé"] : [])].join(" + ")})` : "")
      + ` · ${r.deliveries} entregas em ${total} paradas`),
    el("p", { class: "tally", id: "summary-tally", hidden: "" }),
    ...(!eq.length ? [] : [el("dl", { class: "ranges" },
      el("div", {}, el("dt", {}, "Entregas"), el("dd", {}, range(eq.map((d) => d.deliveries)))),
      el("div", {}, el("dt", {}, "Tempo"), el("dd", {}, fmtRange(times, fmtMin))),
      el("div", {}, el("dt", {}, "Km"), el("dd", {}, `${fmtRange(kms, Math.round)} km`)),
      el("div", {}, el("dt", {}, "Paradas"), el("dd", {}, range(counts))),
    )]),
    ...(outside && eq.length ? [el("p", { class: "ranges-cap" }, (eq.length > 1 ? `Faixas e veredito: só as ${eq.length} rotas de moto da divisão.` : "Faixas: só a rota de moto da divisão.") + ` À parte: ${whyApart}.`)] : []),
    ...(outside || zones.length ? [el("ul", { class: "outside" },
      ...zones.map((z) => {
        const ds = dr.filter((d) => d.group === z.name);
        return el("li", {}, el("span", { class: "plates" }, ...ds.map(plate)),
          el("span", {}, el("strong", {}, z.name), ` · ${zoneCount(z.deliveries)} · ${z.profile === "pe" ? "a pé" : "moto"}`,
            !ds.length ? " · sem entregas hoje" : z.unassigned ? ` · ${ds[0].unassigned ? "sem entregador" : ds[0].label} · ~${fmtMin(ds[0].total_min)}` : ` · ${fmtRange(ds.map((d) => d.total_min), fmtMin)} por entregador${ds.some((d) => d.rest_deliveries) ? ", contando o restante" : ""}`,
            z.near_border ? ` · ${z.near_border} parada${z.near_border === 1 ? "" : "s"} a até 80 m do contorno (dentro ou fora): confira o lado` : ""));
      }),
      ...(leftover ? [el("li", {}, el("span", { class: "plates" }, plate(leftover)),
        el("span", {}, el("strong", {}, routeName(leftover)), ` · ${leftover.deliveries} entrega${leftover.deliveries === 1 ? "" : "s"} · ${leftover.unassigned ? "sem entregador" : leftover.label} · ~${fmtMin(leftover.total_min)}`))] : []),
      ...(walker ? [el("li", {}, el("span", { class: "plates" }, plate(walker)),
        el("span", {}, el("strong", {}, walker.label), ` · ${walker.deliveries} entrega${walker.deliveries === 1 ? "" : "s"} em ${walker.count} parada${walker.count === 1 ? "" : "s"} · a pé · ~${fmtMin(walker.total_min)} · ~${Math.round(walker.km)} km`))] : []))] : []),
    ...(() => {
      // rota de moto que não cabe num turno: dito com todas as letras, antes dos outros avisos
      const max = r.route_max_hours || 10;
      const long = dr.filter((d) => d.mode === "moto" && d.total_min > max * 60).map((d) => el("p", { class: "alert-line" }, icon("alert"), " ",
        `A rota ${d.leftover ? routeName(d) : d.label} tem ${d.deliveries} entregas e leva cerca de ${fmtMin(d.total_min)}: não cabe num turno de ${max} h. `
        + (d.leftover ? "Acrescente entregadores ou desenhe zonas para dividir o que ficou de fora." : "Coloque mais entregadores nela.")));
      const alerts = [...(r.pedestrian?.warning ? [r.pedestrian.warning] : []), ...zones.filter((z) => z.warning).map((z) => `${z.name}: ${z.warning}`), ...(r.zone_warnings || [])];
      if (alerts.length > 1) return [...long, el("details", { class: "alerts" }, el("summary", {}, icon("alert"), ` ${alerts.length} avisos sobre as zonas`, icon("chevron")), ...alerts.map((w) => el("p", { class: "alert-line" }, w)))];
      return [...long, ...alerts.map((w) => el("p", { class: "alert-line" }, icon("alert"), " ", w))];
    })(),
    ...outOfBandTexts(r).map((t) => el("p", { class: "alert-line" }, icon("alert"), " ", t)),
    ...(eq.length > 1 ? [el("p", { class: `verdict ${verdictKind}` }, verdictKind === "ok" ? icon("check") : icon("alert"), " ",
      `Rotas ${outside ? "da divisão " : ""}${verdictWord}. Diferença entre a menor e a maior: tempo ${spreads.tempo}% · km ${spreads.km}%.`)] : []),
    ...(eq.length > 1 && worst > 15 ? [outliers(eq, spreads, kmCounts, usedPreset)].filter(Boolean) : []),
    ...(r.stamp_failed?.length ? [el("p", { class: "alert-line" }, icon("alert"), " ", unstampedText(r.stamp_failed))] : []),
    el("p", { class: "alert-line", id: "summary-out", hidden: "" }),
    ...(r.risk?.areas ? [el("p", { class: "hint" }, r.risk.avoided
      ? "O km foi calculado desviando das zonas de risco desenhadas. O link do Google Maps pode passar por elas."
      : "O km não desvia das zonas de risco: isso só acontece com o mapa offline de ruas. O link do Google Maps também pode passar por elas.")] : []),
    ...(r.unrouted.length && !state.leftOut?.revisar && !state.leftOut?.nao_lidas ? [el("p", { class: "alert-line" }, icon("alert"), " ",
      `${r.unrouted.length} entrega${r.unrouted.length > 1 ? "s ficaram" : " ficou"} de fora destas rotas. `, reviewBtn)] : []),
  );
  renderLeftOut();
  $("calc-notes").textContent = notes.join(" · ") + ".";
  const byStreet = r.drivers.some((d) => d.path);
  $("legend").textContent = "Cada cor é uma rota e a letra dela marca a primeira parada. Círculo grande = partida; pino azul = chegada. "
    + (byStreet ? "Linhas seguem as ruas." : "Linhas retas, não as ruas.") + (walker ? " Contorno tracejado = zona do entregador a pé." : "") + ((r.zones || []).length ? " Contornos coloridos = zonas que você desenhou." : "");
  $("csv-all").href = `/api/jobs/${state.job}/export.csv`;
  $("pdf-all").href = pdfHref(""); $("pdf-all").hidden = $("numerar-field").hidden = !r.has_pages;
  state.texts = dr.map((d) => ({ rota: routeText(d, r.depot.address), links: linksText(d) }));
  // com um resultado já na tela (mover, "Quem leva?"), as marcas vêm dela; depois de recarregar, do navegador
  const shown = state.result && { routes: routeSigs(state.result), sent: state.sent, printed: state.printed, reprint: state.reprint };
  state.result = r; state.sig = resultSig(r); state.lastCopy = null; state.phones = phoneByLabel();
  state.sent = loadSent(r, shown || storedMark(SENT_KEY)) || dr.map(() => ({ rota: false, links: false }));
  Object.assign(state, loadPrinted(r, shown || storedMark(PRINTED_KEY)));
  saveSent(); savePrinted();
  for (const [id, label] of [["copy-all-routes", "Copiar todas as rotas"], ["copy-all-links", "Copiar todos os links"]]) {
    const b = $(id); b.classList.remove("done"); b.replaceChildren(icon("copy"), " ", label);
  }
  document.body.classList.add("has-result"); placeGuide();
  drawMap(r);
  renderLegend(r);

  const maxM = Math.max(...eqm, 1), box = $("drivers-out"); box.replaceChildren();
  dr.forEach((d, i) => {
    const body = el("div", { class: "body", hidden: "", id: `body-${i}` });
    const toggle = el("button", { class: "dtoggle", "aria-expanded": "false", "aria-controls": `body-${i}` }, d.label, icon("chevron"));
    toggle.addEventListener("click", () => {
      const open = toggle.getAttribute("aria-expanded") === "true";
      if (!open && !body.childElementCount) fillBody(body, d, mostApprox);
      toggle.setAttribute("aria-expanded", String(!open)); body.hidden = open;
    });
    // O nome acessível é o texto visível + o entregador (oculto): o estado "copiada" fica audível.
    const copyRoute = el("button", { class: "ghost copy-rota", "data-who": d.label }, icon("copy"), " Copiar rota", el("span", { class: "sr" }, ` de ${d.label}`));
    const copyLinks = el("button", { class: "ghost copy-links", "data-who": d.label }, icon("copy"), " Copiar links", el("span", { class: "sr" }, ` de ${d.label}`));
    copyRoute.addEventListener("click", () => copyKind(i, "rota"));
    copyLinks.addEventListener("click", () => copyKind(i, "links"));
    const more = el("details", { class: "more" },
      el("summary", { "aria-label": `Mais ações de ${d.label}` }, "Mais", icon("chevron")),
      el("div", { class: "menu" },
        el("button", { onclick: () => { more.open = false; printSheets([d], `Rota ${d.route} — ${d.label}`); } }, icon("print"), " Imprimir lista completa"),
        el("button", { class: "mark-sent", onclick: () => { more.open = false; toggleSent(i); } }, icon("check"), " Marcar como enviado, sem copiar"),
        el("a", { href: d.links[0].url, target: "_blank", rel: "noopener", onclick: () => (more.open = false) }, icon("map"), " Abrir trecho 1 no Maps (nova aba)"),
        ...(r.has_pages ? [el("a", { "data-pdf": `driver=${d.index}`, href: pdfHref(`driver=${d.index}`), target: "_blank", rel: "noopener", onclick: () => (more.open = false) },
          icon("print"), " Intimações desta rota (PDF, nova aba)")] : []),
        el("a", { href: `/api/jobs/${state.job}/export.csv?driver=${d.index}`, onclick: () => (more.open = false) }, icon("download"), " CSV desta rota")));
    const zoneTxt = d.unassigned ? "sem entregador" : d.group ? [d.group, zoneSplit(d)].filter(Boolean).join(" · ") : d.zones[0] ? `${d.zones[0].name}${d.zones.length > 1 ? ` +${d.zones.length - 1}` : ""}` : "sem paradas";
    const head = el("div", { class: "dhead" },
      el("span", { class: "swatch", style: `background:${color(i)}` }, d.route),
      el("div", { class: "dname" }, el("h3", { class: "dtitle" }, toggle), el("span", { class: "zone" }, zoneTxt, el("span", { class: "chip sent", hidden: "" }, icon("check"), " enviado"), el("span", { class: "chip printed", hidden: "" }, icon("print"), " aberta para impressão"), el("span", { class: "chip warn reprint", hidden: "" }, icon("alert"), " imprimir de novo")),
        ...(r.has_pages && d.deliveries ? [el("span", { class: "envs" }, `Envelopes ${d.route} 1${d.deliveries > 1 ? `–${d.deliveries}` : ""}`)] : [])),
      el("div", { class: "dnums" }, el("span", {}, `${d.count} paradas · ${d.deliveries} entregas`), el("span", {}, fmtMin(d.total_min)), el("span", {}, `${Math.round(d.km)} km`)),
      el("div", { class: "bar" + (outsideDriver(d) ? " hatch" : ""), role: "img", "aria-label": `${d.label}: ${CRIT[by]} em relação à maior rota da divisão, ${Math.round((metric(d) / maxM) * 100)}%${outsideDriver(d) ? " (fora da divisão)" : ""}`, style: `--bar:${color(i)}` }, el("i", { style: `width:${Math.min(100, (metric(d) / maxM) * 100)}%` })),
      el("div", { class: "dact" }, copyRoute, copyLinks, more),
    );
    const row = el("article", { class: "driver" + (outsideDriver(d) ? " outside" : ""), "data-i": String(i), style: `--d:${i}` }, head, whoForm(d), body);
    head.addEventListener("mouseenter", () => highlight(i)); head.addEventListener("mouseleave", () => highlight(null));
    head.addEventListener("focusin", () => highlight(i)); head.addEventListener("focusout", () => highlight(null));
    box.append(row);
  });
  state.sent.forEach((_, i) => refreshSent(i));
  refreshPrinted();
  const resumedN = state.sent.filter((s) => s.rota || s.links).length;
  $("sent-last").textContent = resumedN ? `Retomando de onde parou: ${resumedN} entregador${resumedN > 1 ? "es" : ""} já marcado${resumedN > 1 ? "s" : ""} como enviado${resumedN > 1 ? "s" : ""}.` : "";
  updateSendbar(); updatePlan();   // "Calcular rotas" vira "Recalcular rotas"
  // a conta e a trava mudam com o cálculo: pinta o que já se sabe e confere no servidor
  paintJobState();
  const job = state.job;
  api(`/api/jobs/${job}`).then((j) => { if (state.job === job) syncJobState(j); }).catch(() => {});
  // espera o layout assentar e a restauração de rolagem do navegador (no recarregamento o painel acabou de aparecer)
  if (!opts.keepScroll) setTimeout(() => $("s3").scrollIntoView({ behavior: "smooth", block: "start" }), 300);
  if (r.manual_moves) $("calc-notes").textContent += ` ${r.manual_moves} parada${r.manual_moves > 1 ? "s" : ""} movida${r.manual_moves > 1 ? "s" : ""} à mão: o equilíbrio pode ter piorado.`;
  kmOnResult();
}

// Aviso depois de mover: todas as rotas que ainda esperam reimpressão, não só as duas mexidas.
const routesText = (codes) => (codes.length > 1 ? `rotas ${codes.slice(0, -1).join(", ")} e ${codes.at(-1)}` : `rota ${codes[0]}`);
const reprintText = (codes) => (!codes.length ? "" : `Imprima de novo: ${routesText(codes)}.`);

const zoneCount = (n) => `${n} entrega${n === 1 ? "" : "s"} da zona`;
// Quanto de uma rota de zona é da zona e quanto é do restante; "" nas outras rotas.
function zoneSplit(d) {
  const own = d.zone_deliveries, rest = d.rest_deliveries;
  if (!d.group || d.leftover || !(own + rest)) return "";
  if (!own) return `${rest} do restante, nenhuma da zona`;
  return `${own} da zona` + (rest ? ` + ${rest} do restante` : "");
}
// Rotas fora da faixa de km. Só a rota só de zona, acima da média, pode pôr a culpa nela.
function outOfBandTexts(r) {
  const out = r.drivers.filter((d) => r.out_of_band.includes(d.route));
  const loaded = r.drivers.filter((d) => d.balanced && d.deliveries);
  const mean = loaded.reduce((a, d) => a + d.km, 0) / loaded.length;
  const zoned = (d) => !!d.group && d.zone_deliveries > 0 && d.rest_deliveries === 0 && d.km > mean;
  return [true, false].flatMap((byZone) => {
    const codes = out.filter((d) => zoned(d) === byZone).map((d) => d.route);
    if (!codes.length) return [];
    const one = codes.length === 1, who = routesText(codes);
    const why = !byZone ? "" : one ? ": a zona dela não permite dividir mais" : ": as zonas delas não permitem dividir mais";
    return [`${who[0].toUpperCase()}${who.slice(1)} ${one ? "ficou" : "ficaram"} fora da faixa de km${why}.`];
  });
}

// ---- mover uma parada para outro entregador de moto, com o antes e depois dos dois
const routeTag = (x) => `Rota ${x.route} (${x.label})`;    // duas rotas podem ter o mesmo nome: o código distingue
const rangeTxt = (arr, f) => !arr.length ? "–" : (Math.min(...arr) === Math.max(...arr) ? f(arr[0]) : `${f(Math.min(...arr))}–${f(Math.max(...arr))}`);
function moveSelect(d, s) {
  const sel = el("select", { class: "move", "aria-label": `Mover a parada ${s.order} (${s.name}) para outro entregador` },
    el("option", { value: "" }, "Mover para…"),
    ...state.result.drivers.filter((x) => x.mode === "moto" && x.index !== d.index)
      .map((x) => el("option", { value: String(x.index) }, `${x.route} · ${x.label}${x.group ? ` (${x.group})` : ""}`)));
  sel.addEventListener("change", () => startMove(s, sel));
  return sel;
}
async function startMove(s, sel) {
  const to = parseInt(sel.value); sel.value = "";
  if (Number.isNaN(to)) return;
  let pv;
  try { pv = await post(`/api/jobs/${state.job}/move`, { stop: s.id, to, preview: true }); }
  catch (e) { $("sent-last").textContent = e.message; announce(e.message); return; }
  const dr = state.result.drivers;
  const tag = (k) => routeTag(dr.find((x) => x.index === k)), from = tag(pv.from), dest = tag(pv.to);
  const after = dr.map((x) => x.index === pv.from ? { ...x, ...pv.after.from } : x.index === pv.to ? { ...x, ...pv.after.to } : x);
  const row = (label, b, a) => el("tr", {}, el("th", {}, label),
    el("td", {}, `${b.deliveries} → ${a.deliveries}`), el("td", {}, `${fmtMin(b.total_min)} → ${fmtMin(a.total_min)}`), el("td", {}, `${Math.round(b.km)} → ${Math.round(a.km)} km`));
  $("move-lede").textContent = `${pv.deliveries > 1 ? `${pv.deliveries} entregas do mesmo endereço` : "A entrega"} (${addrText(pv)}) sai da ${from} e vai para a ${dest}. As duas rotas são reordenadas.`;
  $("move-table").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", {}, "Entregas"), el("th", {}, "Tempo"), el("th", {}, "Km"))),
    el("tbody", {}, row(from, pv.before.from, pv.after.from), row(dest, pv.before.to, pv.after.to)));
  const eq = dr.filter((x) => x.balanced), eqAfter = after.filter((x) => x.balanced);
  const change = (f, fmt) => `${rangeTxt(eq.map(f), fmt)} → ${rangeTxt(eqAfter.map(f), fmt)}`;
  $("move-balance").textContent = eq.some((x) => x.index === pv.from || x.index === pv.to)
    ? `Nas rotas de moto da divisão: tempo ${change((x) => x.total_min, fmtMin)} · km ${change((x) => x.km, (v) => String(Math.round(v)))} · entregas ${change((x) => x.deliveries, String)}.`
    : "Nenhuma das duas entra na divisão: as faixas não mudam.";
  const marked = [pv.from, pv.to].filter((k) => state.sent[k] && (state.sent[k].rota || state.sent[k].links)).map(tag);
  // cada rota conta os seus envelopes: só os das duas mexidas mudam
  const renum = state.result.has_pages ? dr.filter((x) => x.index === pv.from || x.index === pv.to).map(routeTag) : [];
  const warn = [
    ...(marked.length ? [`${marked.join(" e ")} já ${marked.length > 1 ? "estão marcadas" : "está marcada"} como enviada${marked.length > 1 ? "s" : ""}: a rota muda e a marca será desfeita.`] : []),
    ...(renum.length ? [`Os números dos envelopes mudam só nestas duas rotas: ${renum.join(" e ")}. Se já imprimiu as intimações delas, imprima de novo.`] : []),
  ];
  $("move-warn").hidden = !warn.length;
  $("move-warn").textContent = warn.join(" ");
  const dlg = $("move-dialog"); dlg._move = { pv, marked, from, dest };
  dlg.showModal(); $("move-go").focus();
}
function tellUnread() {
  const msg = "A mudança foi aplicada, mas não consegui ler o resultado: recarregue a página.";
  $("sent-last").textContent = msg; announce(msg);
}
async function commitMove({ pv, marked, from, dest }) {
  const round = state.round;   // lista apagada ou outro cálculo no meio: a resposta atrasada não mexe em nada
  try { await post(`/api/jobs/${state.job}/move`, { stop: pv.stop, to: pv.to, preview: false }); }
  catch (e) { if (state.round === round) { $("sent-last").textContent = e.message; announce(e.message); } return; }
  if (state.round !== round) return;
  let r = null;
  try { r = await fetchResult(); } catch {}
  if (state.round !== round) return;
  if (!r) return tellUnread();
  const drafts = whoDrafts();
  renderResult(r, { keepScroll: true });   // as duas rotas mudaram: o redesenho ajusta as marcas delas
  restoreDrafts(drafts);
  [pv.from, pv.to].forEach((k) => document.querySelector(`.driver[data-i="${k}"] .dtoggle`)?.click());
  $("sent-last").textContent = [`Parada movida da ${from} para a ${dest}. As duas rotas foram reordenadas${marked.length ? " e as marcas de envio delas foram desfeitas" : ""}.`,
    reprintText(r.drivers.map((d) => d.route).filter((c) => state.reprint.includes(c)))].filter(Boolean).join(" ");
  announce($("sent-last").textContent);
}

// ---- memória de endereços corrigidos (opcional): o servidor guarda só texto do endereço e posição
async function memRefresh() {
  try {
    const m = await api("/api/enderecos");
    $("mem-on").checked = m.enabled;
    $("mem-summary").textContent = m.enabled ? `· ligada, ${m.count} endereço${m.count === 1 ? "" : "s"}` : "";
    $("mem-forget").disabled = !m.count;
  } catch { $("addr-memory").hidden = true; }
}
function memInit() {
  $("mem-on").addEventListener("change", async () => { try { await api("/api/enderecos", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: $("mem-on").checked }) }); } catch {} memRefresh(); });
  twoStep($("mem-forget"), "Confirmar: esquecer tudo", async () => { try { await api("/api/enderecos", { method: "DELETE" }); } catch {} memRefresh(); announce("Endereços lembrados apagados"); });
  memRefresh();
}

// ---- fila de envio: quantos já receberam as duas mensagens e qual é a próxima
function nextMessage() {
  for (let i = 0; i < state.sent.length; i++) {
    if (!state.sent[i].rota) return { i, kind: "rota" };
    if (!state.sent[i].links) return { i, kind: "links" };
  }
  return null;
}
function updateSendbar() {
  const n = state.sent.length, done = state.sent.filter((s) => s.rota && s.links).length, nx = nextMessage();
  const msgs = state.sent.reduce((a, s) => a + s.rota + s.links, 0);
  const who_ = state.result.drivers.some((d) => d.unassigned) ? "rotas" : "entregadores";
  $("sent-count").textContent = done === n ? `Tudo enviado: rota e links ${who_ === "rotas" ? "das" : "dos"} ${n} ${who_}` : `${done} de ${n} ${who_} com rota e links enviados`;
  $("sendbar").classList.toggle("all-done", n > 0 && done === n);
  document.querySelector(".s3-end .hint").textContent = n > 0 && done === n
    ? "Tudo enviado. Se quiser, apague a lista, os nomes e os endereços da memória deste computador."
    : "Terminou de enviar? Apague a lista, os nomes e os endereços da memória deste computador.";
  if (n && done === n && state.sentOneByOne) markSeasoned();   // envio completo de verdade, não o "copiar todas"
  $("sent-meter").style.width = `${n ? (msgs / (2 * n)) * 100 : 0}%`;   // avança a cada mensagem, não só a cada entregador
  const btn = $("copy-next");
  btn.disabled = !nx;
  const who = nx && state.result.drivers[nx.i].label, wa = nx && state.phones?.[who];
  btn.querySelector("use").setAttribute("href", wa ? "#i-chat" : "#i-copy");
  $("copy-next-label").textContent = !nx ? "Tudo enviado"
    : wa ? `Abrir WhatsApp de ${who}: ${nx.kind === "rota" ? "rota" : "links"}`
    : `Copiar ${nx.kind === "rota" ? "rota" : "links"} de ${who}`;
  // no celular, a mesma ação fica fixa na base quando a fila sai da tela
  $("fab-label").textContent = $("copy-next-label").textContent;
  $("copy-next-fab").querySelector("use").setAttribute("href", !nx ? "#i-check" : wa ? "#i-chat" : "#i-copy");
  $("copy-next-fab").disabled = !nx;
  for (const id of ["next-plate", "next-plate-fab"]) {
    const pl = $(id); pl.hidden = !nx;
    if (nx) { pl.textContent = state.result.drivers[nx.i].route; pl.style.background = color(nx.i); }
  }
  syncFab();
}
function syncFab() {
  const on = !!state.result && !$("s3").hidden && state.barVisible === false;
  $("fab").hidden = !on; document.body.classList.toggle("fab-on", on);
}
function fabInit() {
  $("copy-next-fab").addEventListener("click", copyNext);
  if (!("IntersectionObserver" in window)) return;
  new IntersectionObserver(([e]) => { state.barVisible = e.isIntersecting; syncFab(); }).observe($("sendbar"));
}
// Telefones editados na lista de entregadores valem na hora para a fila (sem recalcular).
function refreshPhones() {
  if (!state.result) return;
  state.phones = phoneByLabel();
  state.sent.forEach((_, i) => refreshSent(i)); updateSendbar();
}
// Clique duplo não pode copiar os links por cima da rota antes de ela ser colada.
async function copyNext() {
  const nx = nextMessage(); if (!nx || Date.now() - (state.lastNextAt || 0) < 700) return;
  state.lastNextAt = Date.now();
  await copyKind(nx.i, nx.kind);
}
// Atalho: tecla C copia a próxima mensagem. Só vale com o foco na tela de rotas (ou em nenhum lugar),
// nunca em campos, links ou botões de outras partes: uma tecla solta não dispara nada por acidente.
document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() !== "c" || e.ctrlKey || e.metaKey || e.altKey || !state.result || $("s3").hidden) return;
  const t = e.target;
  if (t.closest && t.closest("input, textarea, select, [contenteditable], dialog")) return;
  if (t !== document.body && !$("s3").contains(t)) return;
  e.preventDefault(); copyNext();
});

function fillBody(body, d, mostApprox) {
  const links = el("div", { class: "links" }, ...d.links.map((l, k) =>
    el("a", { href: l.url, target: "_blank", rel: "noopener" },
      l.first > l.last ? `Trecho ${k + 1} · última parada → chegada` : `Trecho ${k + 1} · paradas ${l.first}–${l.last}${l.ends_at_depot ? " → chegada" : ""}`)));
  const rows = d.stops.map((s) => {
    const multi = s.n_deliveries > 1, approx = !mostApprox && s.precision === "aproximado";
    const mark = el("span", { class: "approx" }, " ", icon("alert"), " aproximada");
    const byCep = (note) => (note ? el("span", { class: "bycep" }, icon("alert"), ` ${note}`) : "");   // rua deduzida pelo CEP
    // Várias entregas: cada uma é um bloco (nome, endereço, código) com linha própria no cartão do celular (--r).
    const cell = (cls, pick, single) => el("td", { class: cls },
      multi ? s.deliveries.map((x, j) => el("div", { class: "d", style: `--r:${3 * j}` }, pick(x), cls === "c-addr" && j === 0 && approx ? mark.cloneNode(true) : "", cls === "c-addr" ? byCep(x.note) : "")) : single,
      !multi && cls === "c-addr" && approx ? mark : "", !multi && cls === "c-addr" ? byCep(s.note) : "");
    return el("tr", multi ? { class: "multi", style: `--span:${3 * s.n_deliveries}` } : {},
      el("td", { class: "num c-n" }, el("span", { class: "ord", style: `--rc:${color(d.index)}` }, String(s.order)), multi ? el("span", { class: "badge" }, `${s.n_deliveries}×`) : ""),
      cell("c-name", (x) => el("span", {}, seqTag(x), " ", x.name), el("span", {}, seqTag(s.deliveries[0]), " ", s.name)), cell("c-addr", addrText, addrText(s)), cell("c-code", (x) => x.code, s.code),
      el("td", { class: "num c-leg" }, `+${Math.round(s.leg_min)} min · ${s.leg_km.toFixed(1).replace(".", ",")} km`),
      el("td", { class: "num c-eta" }, fmtMin(s.eta_min)),
      el("td", { class: "c-move" }, ...(d.mode === "moto" && state.result.drivers.filter((x) => x.mode === "moto").length > 1 ? [moveSelect(d, s)] : [])));
  });
  body.append(el("p", { class: "hint" }, "Links do Maps (abra na ordem):"), links,
    el("table", { class: "stops" },
      el("thead", {}, el("tr", {}, ...["#", "Nome", "Endereço", "Rastreio", "Trecho", "Chega em", "Mover"].map((h, k) => el("th", { class: [0, 4, 5].includes(k) ? "num" : "" }, h)))),
      el("tbody", {}, rows)));
}

// Mapa expandido = janela: foco preso dentro, Esc fecha, enquadra a rota em destaque (ou todas).
function setMapExpanded(on) {
  const box = $("s3-map");
  box.classList.toggle("expanded", on);
  document.body.classList.toggle("map-open", on);
  if (on) { box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); }
  else { box.removeAttribute("role"); box.removeAttribute("aria-modal"); }
  const b = $("map-expand"); b.textContent = on ? "Fechar mapa (Esc)" : "Expandir mapa"; b.setAttribute("aria-pressed", on);
  b.focus();
  if (state.map) setTimeout(() => { state.map.invalidateSize(); fitRoute(state.focusRoute); }, 80);
}
function fitRoute(i) {
  const pts = i == null ? state.allPts : state.routes[i]?.pts;
  if (state.map && pts?.length) state.map.fitBounds(pts, { padding: [24, 24] });
}
$("map-expand").addEventListener("click", () => setMapExpanded(!$("s3-map").classList.contains("expanded")));
document.addEventListener("keydown", (e) => {
  if (!document.body.classList.contains("map-open")) return;
  if (e.key === "Escape") return setMapExpanded(false);
  if (e.key === "Tab") {
    const f = [...$("s3-map").querySelectorAll("button, a[href], [tabindex]:not([tabindex='-1'])")].filter((x) => x.offsetParent);
    if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  }
});

// Legenda: cor + letra + nome; clicar destaca a rota no mapa e enquadra só ela (clicar de novo volta a todas).
function renderLegend(r) {
  state.focusRoute = null;
  $("map-legend").replaceChildren(...r.drivers.map((d, i) => {
    const b = el("button", { type: "button", class: "lg", "aria-pressed": "false" },
      el("span", { class: "swatch", style: `background:${color(i)}`, "aria-hidden": "true" }, d.route),
      el("span", { class: "sr" }, `Rota ${d.route}, `), el("span", { class: "lg-name" }, d.label));
    b.addEventListener("click", () => {
      state.focusRoute = state.focusRoute === i ? null : i;
      $("map-legend").querySelectorAll(".lg").forEach((x, k) => x.setAttribute("aria-pressed", String(k === state.focusRoute)));
      highlight(null); fitRoute(state.focusRoute);
    });
    return b;
  }));
}

// Polyline codificada (formato do Google, precisão 5) -> [[lat, lon], ...]
function decodePolyline(s) {
  const out = []; let i = 0, lat = 0, lon = 0;
  const next = () => { let r = 0, sh = 0, b; do { b = s.charCodeAt(i++) - 63; r |= (b & 31) << sh; sh += 5; } while (b >= 32); return r & 1 ? ~(r >> 1) : r >> 1; };
  while (i < s.length) { lat += next(); lon += next(); out.push([lat / 1e5, lon / 1e5]); }
  return out;
}

// No celular um dedo sobre o mapa faria pan e prenderia a rolagem da página: o arrastar fica desligado, com um botão
// para ligar. O pinch (dois dedos) continua dando zoom e toques continuam valendo (desenhar zona, ver dica).
function touchGuard(map, host) {
  if (!L.Browser.mobile) return;
  map.dragging.disable();
  const b = el("button", { type: "button", class: "ghost map-pan", "aria-pressed": "false" }, "Mover o mapa com um dedo");
  b.addEventListener("click", () => {
    const on = b.getAttribute("aria-pressed") !== "true";
    on ? map.dragging.enable() : map.dragging.disable();
    b.setAttribute("aria-pressed", String(on)); b.textContent = on ? "Parar de mover o mapa" : "Mover o mapa com um dedo";
  });
  host.insertAdjacentElement("afterend", b);
}
// Fundo do mapa: o do pacote offline; sem ele, o servidor do OSM (só fora do modo isolado).
function addBasemap(map) {
  const attribution = '© <a href="https://openstreetmap.org/copyright">OpenStreetMap</a> · Endereços: IBGE';
  if (state.cfg.basemap && window.protomapsL) {
    protomapsL.leafletLayer({ url: "/mapa/basemap.pmtiles", flavor: "light", lang: "pt", maxDataZoom: 15, attribution: `${attribution} · Protomaps` }).addTo(map);
  } else if (!state.cfg.offline) {
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution }).addTo(map);
  }
}

function drawMap(r) {
  if (!state.map) {
    state.map = L.map("map", { preferCanvas: true, maxZoom: 18 });
    addBasemap(state.map); touchGuard(state.map, $("map"));
    $("map-toggle").addEventListener("click", () => {
      const box = $("s3-map"), on = !box.classList.contains("shown");
      box.classList.toggle("shown", on); $("map-toggle").setAttribute("aria-expanded", String(on));
      $("map-toggle").textContent = on ? "Ocultar o mapa" : "Ver o mapa das rotas";
      if (on) setTimeout(() => { state.map.invalidateSize(); if (state.allPts) state.map.fitBounds(state.allPts, { padding: [20, 20] }); }, 50);
    });
  }
  state.routes.forEach((o) => o.layers.forEach((l) => l.remove())); state.routes = [];
  if (state.zoneLayer) { state.zoneLayer.remove(); state.zoneLayer = null; }
  (state.zoneLayers || []).forEach((l) => l.remove()); state.zoneLayers = [];
  (r.zones || []).forEach((z, i) => state.zoneLayers.push(
    L.polygon(z.polygon, { color: zcolor(i), weight: 2, dashArray: z.profile === "pe" ? "6 6" : null, fillOpacity: 0.07 })
      .bindTooltip(`${z.name} · ${z.deliveries} entrega${z.deliveries === 1 ? "" : "s"}`, { sticky: true }).addTo(state.map)));
  if (r.pedestrian?.active && r.pedestrian.polygon?.length) {   // zona do entregador a pé
    state.zoneLayer = L.polygon(r.pedestrian.polygon, { color: "#7c3aed", weight: 2, dashArray: "6 6", fillOpacity: 0.06, interactive: false }).addTo(state.map);
  }
  const all = [[r.depot.lat, r.depot.lon]];
  r.drivers.forEach((d, i) => {
    const c = color(i), pts = [[d.start.lat, d.start.lon], ...d.stops.map((s) => [s.lat, s.lon]), [d.end.lat, d.end.lon]];
    // Com OSRM vem o trajeto por ruas; sem ele, liga as paradas em linha reta.
    const line = L.polyline(d.path ? decodePolyline(d.path) : pts, { color: c, weight: 2, opacity: 0.6, dashArray: d.mode === "pe" ? "6 6" : null }).addTo(state.map);
    const dots = d.stops.map((s) => L.circleMarker([s.lat, s.lon], { radius: 4, color: c, fillColor: c, fillOpacity: 0.9, weight: 1 })
      .bindTooltip(`${d.label} · #${s.order}`).addTo(state.map));
    const layers = [line, ...dots];
    if (d.stops[0]) {
      const pin = L.marker([d.stops[0].lat, d.stops[0].lon], { icon: L.divIcon({ className: "", html: `<div class="num-pin" style="background:${c}">${d.route}</div>`, iconSize: [28, 22], iconAnchor: [14, 11] }) })
        .bindTooltip(`${d.label}: primeira parada`).addTo(state.map);
      layers.push(pin);
    }
    const start = L.circleMarker(pts[0], { radius: 8, color: "#000", fillColor: c, fillOpacity: 1, weight: 2 }).bindTooltip(`Partida: ${d.label}`).addTo(state.map);
    layers.push(start);
    state.routes.push({ line, dots, layers, pts });
    all.push(...pts);
  });
  const end = L.marker([r.depot.lat, r.depot.lon], { alt: "Ponto de chegada", title: "Chegada", keyboard: false }).bindTooltip("Chegada").addTo(state.map);
  state.routes.push({ line: null, dots: [], layers: [end] });
  // Enquadra assim que o mapa tiver tamanho real (o painel acabou de aparecer e o layout ainda assenta).
  state.fitPending = all; state.allPts = all;
  const fit = () => {
    if (!state.fitPending || !$("map").clientWidth) return;
    state.map.invalidateSize(); state.map.fitBounds(state.fitPending, { padding: [20, 20] }); state.fitPending = null;
  };
  if (!state.mapObserver) { state.mapObserver = new ResizeObserver(fit); state.mapObserver.observe($("map")); }
  requestAnimationFrame(fit); setTimeout(fit, 300);
}
function highlight(i) {
  i = i ?? state.focusRoute ?? null;    // sem passar o mouse, volta à rota escolhida na legenda
  state.routes.forEach((o, k) => {
    if (!o.line) return;
    const on = i === null || i === k;
    o.line.setStyle({ opacity: on ? (i === k ? 0.95 : 0.6) : 0.08, weight: i === k ? 3.5 : 2 });
    o.dots.forEach((d) => d.setStyle({ opacity: on ? 1 : 0.1, fillOpacity: on ? 0.9 : 0.1 }));
  });
}

// ------------------------------------------------------------------ apagar
async function wipe() {
  if (!state.job) return;
  await api(`/api/jobs/${state.job}`, { method: "DELETE" }).catch(() => {});
  state.job = null; state.okCount = 0; state.result = null; state.texts = []; state.sent = [];
  clearSession();
  state.routes.forEach((o) => o.layers.forEach((l) => l.remove())); state.routes = [];
  resetPanels(); show("wipe", false); setHasJob(false); state.lastDiscard = null; zonesOnIngest(); if (typeof riskOnIngest === "function") riskOnIngest();
  setStatus("s1status", "Pronto: lista, nomes, endereços e rotas foram apagados da memória. O elenco salvo neste navegador não foi tocado.", "ok");
  announce("Dados da sessão apagados");
}

// zones.js e risk.js vêm depois deste arquivo: o início espera todos os scripts da página.
document.addEventListener("DOMContentLoaded", () => init().catch((e) => setStatus("s1status", e.message, "err")));
