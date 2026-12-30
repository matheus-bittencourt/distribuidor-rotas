"use strict";
// Entregadores cadastrados (regras em app/driverstore.py): nome e endereço de casa, salvos no servidor em
// data/entregadores.json. A escolha do dia, "Sai de casa", fica em C.on e é lembrada neste navegador (savePrefs).
const C = { list: [], on: {} };

// Mesma chave do servidor (driverstore.key): sem acento, minúsculas, espaços colapsados.
const crewKey = (name) => name.normalize("NFD").replace(/\p{Mn}/gu, "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
const crewFind = (label) => C.list.find((d) => crewKey(d.name) === crewKey(label));
const crewHasHome = (d) => !!d && d.home_lat != null && d.home_lon != null;

// A saída efetiva de uma linha da lista: a digitada vence; senão a casa cadastrada, se a pessoa saiu de casa hoje.
function crewStart(label, start) {
  if (start.address || start.lat != null) return start;
  const d = crewFind(label);
  if (C.on[crewKey(label)] && crewHasHome(d)) return { address: d.home, lat: d.home_lat, lon: d.home_lon };
  return {};
}

// ---- quem veio hoje: a ausência vale só para a lista atual, neste navegador, e não entra nas preferências
const ABSENT_KEY = "distribuidor.ausentes.v1";
let crewAbsent = null;   // cópia em memória, para quando o navegador recusa o armazenamento
function absentKeys() {
  if (!crewAbsent) { try { crewAbsent = JSON.parse(sessionStorage.getItem(ABSENT_KEY)); } catch {} }
  return new Set(crewAbsent?.job === state.job ? crewAbsent.keys : []);   // outra lista: todos presentes
}
function saveAbsent(keys) {
  crewAbsent = { job: state.job, keys: [...keys] };
  try { sessionStorage.setItem(ABSENT_KEY, JSON.stringify(crewAbsent)); } catch {}
}
function clearAbsent() {
  crewAbsent = null;
  try { sessionStorage.removeItem(ABSENT_KEY); } catch {}
}
function presentDrivers() {
  const gone = absentKeys();
  return parseDrivers().filter((d) => !gone.has(crewKey(d.label)));
}
function setAbsent(keys) { saveAbsent(keys); updatePlan(); zSidesSoon(); }

function crewMsg(text, warn = false) {
  const m = $("crew-msg"); m.textContent = text; m.classList.toggle("warnline", warn);
}

async function crewLoad() {
  try { C.list = (await api("/api/entregadores")).drivers || []; C.ready = true; C.failed = false; }
  catch (e) { C.list = []; C.failed = true; crewMsg(`Não consegui ler os entregadores cadastrados (${e.message}).`, true); }
  updatePlan();   // redesenha as listas e a contagem "saem de casa" com o cadastro e a escolha lembrada
}

async function crewPut(list) {
  await api("/api/entregadores", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ drivers: list }) });
  C.list = list;
}

async function crewSave() {
  const name = $("crew-name").value.split(/\s+/).filter(Boolean).join(" "), home = $("crew-home").value.trim();
  if (!name) { crewMsg("Escreva o nome do entregador.", true); return $("crew-name").focus(); }
  if (home && (home.length < 3 || home.length > 200)) { crewMsg("O endereço deve ter de 3 a 200 caracteres.", true); return $("crew-home").focus(); }
  const btn = $("crew-save"); btn.disabled = true;
  try {
    const d = { name, home, home_lat: null, home_lon: null };
    let msg = "Salvo, sem endereço de casa: esta pessoa sai do ponto padrão.", warn = false;
    if (home) {
      let loc;
      try { loc = await post("/api/entregadores/localizar", { address: home }); }
      catch (e) { crewMsg(`Não consegui localizar o endereço (${e.message}). Nada foi salvo; tente de novo.`, true); return; }
      if (loc.found) {
        d.home_lat = loc.lat; d.home_lon = loc.lon;
        msg = loc.precision === "exato" ? "Achado" : "Posição aproximada: confira no Google Maps";
        warn = loc.precision !== "exato";
      } else {
        msg = "Não achei esse endereço: salvei sem posição; esta pessoa não poderá sair de casa até você corrigir"; warn = true;
      }
    }
    const k = crewKey(name), at = C.list.findIndex((x) => crewKey(x.name) === k);
    const list = at < 0 ? [...C.list, d] : C.list.map((x, i) => (i === at ? d : x));
    if (list.length > 100) { crewMsg("O cadastro aceita até 100 entregadores.", true); return; }
    try { await crewPut(list); }
    catch (e) { crewMsg(`Não consegui salvar o entregador (${e.message}).`, true); return; }
    $("crew-name").value = ""; $("crew-home").value = "";
    crewMsg(`${name}: ${msg}`, warn); announce(`${name}: ${msg}`);
    updatePlan();
  } finally { btn.disabled = false; }
}

async function crewRemove(names) {
  try { await crewPut(C.list.filter((d) => !names.includes(d.name))); }
  catch (e) { crewMsg(`Não consegui salvar a alteração (${e.message}).`, true); return false; }
  crewMsg(""); updatePlan();
  return true;
}

function crewSetOn(key, on) {
  if (on) C.on[key] = true; else delete C.on[key];
}

function crewRender() {
  // ---- cadastrados
  $("crew-summary").textContent = C.list.length ? `${C.list.length} cadastrado${C.list.length > 1 ? "s" : ""}` : "nenhum";
  $("crew-list").replaceChildren(...C.list.map((d) => el("li", {},
    el("span", {}, el("strong", {}, d.name), el("span", { class: "muted" }, d.home || "sem endereço de casa")),
    el("span", { class: "chip" + (crewHasHome(d) ? " ok" : " warn") }, crewHasHome(d) ? "com posição" : "sem posição"),
    el("button", { type: "button", class: "link", "aria-label": `Remover ${d.name} do cadastro`, onclick: () => crewRemove([d.name]) }, "Remover"))));
  $("crew-forget").disabled = !C.list.length;

  // ---- quem veio hoje: uma linha por entregador da lista
  const drivers = parseDrivers(), gone = absentKeys(), list = $("home-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  show("home-pick", drivers.length > 0);
  list.replaceChildren(...drivers.map((d, i) => {
    const k = crewKey(d.label), saved = crewFind(d.label), can = crewHasHome(saved), present = !gone.has(k);
    const came = el("input", { type: "checkbox", "data-key": `p${i}`, "aria-label": `Veio hoje: ${d.label}`, "aria-describedby": `home-zone-${i}` });
    came.checked = present;
    came.addEventListener("change", () => {
      const keys = absentKeys();
      if (came.checked) keys.delete(k); else keys.add(k);
      setAbsent(keys);
    });
    const zone = zActive().find((z) => zHas(z, d.label));
    // endereço digitado na linha: a saída não vem do cadastro (nem da escolha de hoje)
    const typed = (d.start.address || d.start.lat != null) && !(C.on[k] && can && d.start.lat === saved.home_lat && d.start.address === saved.home);
    const box = el("input", { type: "checkbox", "data-key": `h${i}`, "aria-label": `Sai de casa: ${d.label}` });
    box.checked = typed || (!!C.on[k] && can);
    box.disabled = !present || typed || !can;
    if (typed) box.title = "Endereço digitado na lista";
    else if (!can) box.title = "Sem endereço cadastrado com posição";
    box.addEventListener("change", () => { crewSetOn(k, box.checked); savePrefs(); updatePlan(); });
    const label = el("label", { class: "check home", ...(box.title ? { title: box.title } : {}) }, box, " Sai de casa");
    return el("li", {}, el("label", { class: "check who" }, came, el("strong", {}, d.label)),
      el("span", { class: "muted", id: `home-zone-${i}` }, !present ? "ausente" : zone ? zName(zone, Z.list.indexOf(zone)) : "sem zona"), label);
  }));
  if (focused) list.querySelector(`input[data-key="${focused}"]`)?.focus();
}

function crewInit() {
  $("crew-save").addEventListener("click", crewSave);
  twoStep($("crew-forget"), "Confirmar: esquecer todos", async () => {
    if (await crewRemove(C.list.map((d) => d.name))) announce("Entregadores cadastrados apagados");
  });
  $("crew-present").addEventListener("click", () => { setAbsent([]); announce("Todos presentes"); });
  $("home-all").addEventListener("click", () => {
    presentDrivers().forEach((d) => { if (crewHasHome(crewFind(d.label))) crewSetOn(crewKey(d.label), true); });
    savePrefs(); updatePlan();
  });
  $("home-none").addEventListener("click", () => { C.on = {}; savePrefs(); updatePlan(); });
  return crewLoad();
}
