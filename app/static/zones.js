"use strict";
// Zonas desenhadas no mapa, cada uma com seu grupo de entregadores (regras em app/zonegroups.py).
// Ficam salvas no servidor, em data/zonas.json (ao lado do executável: acompanham o pen drive e não dependem da
// porta nem do navegador). Cópia em localStorage como reserva. Nenhum dado de entrega vai para lá.
const ZONES_KEY = "distribuidor.zonas.v1";
const ZCOLORS = ["#0f766e", "#b45309", "#1d4ed8", "#be185d", "#4d7c0f", "#7e22ce", "#b91c1c", "#0e7490"];
const zcolor = (i) => ZCOLORS[i % ZCOLORS.length];
const Z = { list: [], centro: { start: "", start_lat: null, start_lon: null, name: "" }, require: false, parity: false, rules: [], stops: [], map: null, layers: [], stopLayer: null, builtin: null, pts: [], job: null, draft: null, edit: null, editMarkers: [] };

let zonesLoaded;
const zonesReady = new Promise((ok) => (zonesLoaded = ok));      // as zonas salvas já chegaram
const zClean = (v) => (Array.isArray(v) ? v : []).filter((z) => z && Array.isArray(z.poly) && z.poly.length >= 3).map((z) => ({
  name: String(z.name || ""), profile: z.profile === "pe" ? "pe" : "moto", labels: Array.isArray(z.labels) ? z.labels.map(String) : [],
  ...zStartOf(z), edge: Number(z.edge) || 0, parity_m: Number(z.parity_m ?? 60), poly: z.poly.map(([a, b]) => [+a, +b]), active: z.active !== false,
}));
const zStartOf = (o) => ({ start: String(o?.start || ""), start_lat: o?.start_lat ?? null, start_lon: o?.start_lon ?? null });
async function zLoad() {
  let fromServer = null;
  try { const saved = await api("/api/zonas"); fromServer = zClean(saved.zones); Z.centro = { ...zStartOf(saved.centro), name: String(saved.centro?.name || "") }; Z.require = !!saved.require; Z.parity = !!saved.parity; Z.rules = saved.rules || []; } catch { /* servidor sem o arquivo: usa a reserva do navegador */ }
  let local = [];
  try { local = zClean(JSON.parse(localStorage.getItem(ZONES_KEY))); } catch {}
  if (fromServer && fromServer.length) Z.list = fromServer;
  else if (local.length) { Z.list = local; zSave(); }          // zonas da versão anterior (só no navegador): passam para o arquivo
  return fromServer !== null;
}
let zTimer = null;
function zSave() {
  try { localStorage.setItem(ZONES_KEY, JSON.stringify(Z.list)); } catch {}
  clearTimeout(zTimer);
  zSidesSoon();
  updatePlan();   // o aviso de cálculo desatualizado aparece e some na hora
  zTimer = setTimeout(async () => {
    const note = $("z-save");
    try { await api("/api/zonas", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ zones: Z.list, centro: Z.centro, require: Z.require, parity: Z.parity, rules: Z.rules }) }); note.textContent = "Zonas salvas no arquivo data/zonas.json."; note.classList.remove("warnline"); }
    catch (e) { note.textContent = `Não consegui salvar no arquivo (${e.message}). As zonas ficam só neste navegador.`; note.classList.add("warnline"); }
  }, 500);
}

// ---- geometria (espelha app/pedestrian.py): dentro do polígono ou a até edgeM metros do contorno
function zEdgeDist(p, poly) {
  const kx = 111320 * Math.cos((p[0] * Math.PI) / 180), ky = 111320;
  let best = Infinity;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    const ax = (a[1] - p[1]) * kx, ay = (a[0] - p[0]) * ky, dx = (b[1] - a[1]) * kx, dy = (b[0] - a[0]) * ky, s2 = dx * dx + dy * dy;
    const t = s2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / s2)) : 0;
    best = Math.min(best, Math.hypot(ax + t * dx, ay + t * dy));
  }
  return best;
}
function zInside(p, poly, edgeM = 0) {
  let inside = false;
  for (let i = 0; i < poly.length; i++) {
    const [y1, x1] = poly[i], [y2, x2] = poly[(i + 1) % poly.length];
    if ((y1 > p[0]) !== (y2 > p[0]) && p[1] < x1 + ((p[0] - y1) * (x2 - x1)) / (y2 - y1)) inside = !inside;
  }
  return inside || zEdgeDist(p, poly) <= Math.max(edgeM, 1);
}

// ---- mapa
function zEnsureMap() {
  if (Z.map) return;
  Z.map = L.map("zmap", { preferCanvas: true, maxZoom: 18, doubleClickZoom: false });
  addBasemap(Z.map); touchGuard(Z.map, $("zmap"));
  Z.map.setView([-30.03, -51.2], 11);
  const bp = state.cfg.pedestrian_polygon;
  if (bp && bp.length) Z.builtin = L.polygon(bp, { color: "#7c3aed", weight: 2, dashArray: "6 6", fillOpacity: 0.06, interactive: false })
    .bindTooltip("Zona a pé do Centro (fixa)", { sticky: true }).addTo(Z.map);
  Z.map.on("click", zMapClick);
}
async function zLoadStops() {
  Z.job = state.job; Z.pts = []; Z.stops = [];
  if (Z.stopLayer) { Z.stopLayer.remove(); Z.stopLayer = null; }
  if (!state.job) return;
  try {
    const list = await api(`/api/jobs/${state.job}/stops`);
    Z.stops = list.filter((s) => s.status === "ok" && s.lat != null);
    Z.pts = Z.stops.map((s) => [s.lat, s.lon]);
  } catch { return; }
  if (!Z.map) return;
  Z.stopLayer = L.layerGroup(Z.pts.map((p) => L.circleMarker(p, { radius: 2.5, color: "#475569", weight: 1, fillOpacity: 0.7, interactive: false }))).addTo(Z.map);
  if (Z.pts.length && !Z.fitted) { Z.fitted = true; Z.map.fitBounds(L.latLngBounds(Z.pts), { padding: [20, 20] }); }
}
function zonesOnIngest() { Z.fitted = false; zLoadStops().then(() => { zRenderList(); zRenderCentro(); zSidesSoon(); }); }

// ---- ponto de partida: um endereço da lista de hoje dentro da área, outro digitado, ou o padrão
function zCoords(text) {
  const m = text.trim().match(/^(-?\d{1,2}[.,]\d+)\s*[,; ]\s*(-?\d{1,3}[.,]\d+)$/);
  return m ? { lat: parseFloat(m[1].replace(",", ".")), lon: parseFloat(m[2].replace(",", ".")) } : null;
}
function zStartPayload(o) {
  const text = o.start.trim();
  if (o.start_lat != null && o.start_lon != null) return { lat: o.start_lat, lon: o.start_lon, address: text };
  if (!text) return {};
  return zCoords(text) || { address: text };
}
function zStartPicker(id, o, poly, edge, label, fallback) {
  const here = new Map();
  for (const s of Z.stops) if (s.address && zInside([s.lat, s.lon], poly, edge)) here.set(s.address, s);
  const days = [...here.keys()].sort((a, b) => a.localeCompare(b, "pt-BR"));
  const picked = o.start_lat != null;
  const sel = el("select", { id }, el("option", { value: "" }, fallback),
    ...(picked && !here.has(o.start) ? [el("option", { value: "saved" }, `Ponto salvo: ${o.start || "posição escolhida"}`)] : []),
    ...days.map((a, k) => el("option", { value: `d${k}` }, a)),
    el("option", { value: "other" }, "Digitar outro endereço ou coordenadas…"));
  sel.value = picked ? (here.has(o.start) ? `d${days.indexOf(o.start)}` : "saved") : o.start || o.other ? "other" : "";
  const text = el("input", { type: "text", maxlength: "200", autocomplete: "off", placeholder: "Rua, número, bairro  ou  -30.0300, -51.2300", "aria-label": `${label}: outro endereço ou coordenadas` });
  text.value = picked ? "" : o.start; text.hidden = sel.value !== "other";
  sel.addEventListener("change", () => {
    const v = sel.value;
    if (v === "saved") return;
    o.other = v === "other"; text.hidden = !o.other;
    const s = v[0] === "d" ? here.get(days[+v.slice(1)]) : null;
    o.start = s ? s.address.slice(0, 200) : ""; o.start_lat = s ? s.lat : null; o.start_lon = s ? s.lon : null;
    text.value = ""; if (o.other) text.focus();
    zSave();
  });
  text.addEventListener("input", () => { o.start = text.value; o.start_lat = o.start_lon = null; zSave(); });
  return el("div", { class: "field zpick" }, el("label", { for: id }, label), sel, text,
    ...(Z.stops.length ? [] : [el("span", { class: "hint" }, "Carregue a lista do dia para escolher um endereço dela.")]));
}
function zRenderCentro() {
  const box = $("ped-pick"), bp = state.cfg?.pedestrian_polygon || [];
  box.replaceChildren(...(bp.length ? [zStartPicker("ped-start", Z.centro, bp, state.cfg.pedestrian_edge_m || 80, "Ponto de partida dele", "Padrão: Praça da Alfândega")] : []));
}

function zDrawPolygons() {
  Z.layers.forEach((l) => l.remove()); Z.layers = [];
  Z.list.forEach((z, i) => {
    const c = zcolor(i);
    Z.layers.push(L.polygon(z.poly, { color: c, weight: 2, dashArray: z.profile === "pe" ? "6 6" : null, fillOpacity: 0.1 })
      .bindTooltip(`${z.name || `Zona ${i + 1}`} · ${z.profile === "pe" ? "a pé" : "moto"}`, { sticky: true }).addTo(Z.map));
  });
}

// ---- desenhar
function zSetMode(drawing) {
  ["z-new", "z-view"].forEach((id) => show(id, !drawing));
  ["z-finish", "z-undo", "z-center", "z-cancel"].forEach((id) => show(id, drawing));
  $("zmap").classList.toggle("drawing", drawing);
  $("z-help").textContent = drawing
    ? "Clique no mapa para marcar os cantos da zona (no mínimo 3). Clique no primeiro ponto ou em Concluir para fechar. Só com o teclado: mova o mapa com as setas e use \"Adicionar ponto no centro do mapa\" (o círculo marca o centro)."
    : (Z.list.length ? "" : "Nenhuma zona ainda. Sem zonas, todos os entregadores dividem tudo, como sempre.");
}
function zDraftDraw() {
  const d = Z.draft; d.layers.forEach((l) => l.remove()); d.layers = [];
  if (d.pts.length > 1) d.layers.push(L.polyline(d.pts, { color: "#0f766e", weight: 2, dashArray: "4 4", interactive: false }).addTo(Z.map));
  d.pts.forEach((p, i) => d.layers.push(L.circleMarker(p, { radius: i === 0 ? 7 : 4, color: "#0f766e", fillColor: "#fff", fillOpacity: 1, weight: 2, interactive: false }).addTo(Z.map)));
}
function zStartDraw() {
  if (Z.edit != null) zStopEdit();
  zEnsureMap(); Z.draft = { pts: [], layers: [] }; zSetMode(true);
}
function zCancelDraw() { if (Z.draft) { Z.draft.layers.forEach((l) => l.remove()); Z.draft = null; } zSetMode(false); }
function zAddPoint(latlng) {
  if (!Z.draft) return;
  const p = [+latlng.lat.toFixed(6), +latlng.lng.toFixed(6)], d = Z.draft;
  if (d.pts.length >= 3) {
    const a = Z.map.latLngToContainerPoint(d.pts[0]), b = Z.map.latLngToContainerPoint(latlng);
    if (Math.hypot(a.x - b.x, a.y - b.y) < 14) return zFinishDraw();
  }
  d.pts.push(p); zDraftDraw();
  announce(`Ponto ${d.pts.length} marcado`);
}
function zMapClick(e) { zAddPoint(e.latlng); }
function zFinishDraw() {
  const d = Z.draft;
  if (!d || d.pts.length < 3) { $("z-help").textContent = "Marque pelo menos 3 pontos para fechar a zona."; return; }
  const poly = d.pts.slice(); zCancelDraw(); zAdd(poly);
}
function zAdd(poly) {
  Z.list.push({ name: `Zona ${Z.list.length + 1}`, profile: "moto", labels: [], ...zStartOf(), edge: 0, parity_m: 60, poly, active: true });
  zSave(); zRender();
  const cards = $("zlist").querySelectorAll(".zcard"); cards[cards.length - 1]?.querySelector("input[type=text]")?.focus();
  announce("Zona criada. Escolha quem atende nela.");
}
function zFromView() {
  zEnsureMap(); const b = Z.map.getBounds(), r = (v) => +v.toFixed(6);
  zAdd([[r(b.getSouth()), r(b.getWest())], [r(b.getSouth()), r(b.getEast())], [r(b.getNorth()), r(b.getEast())], [r(b.getNorth()), r(b.getWest())]]);
}

// ---- editar o contorno: arraste os pontos; duplo clique em um ponto o remove (se sobrarem 3 ou mais)
function zStopEdit() {
  Z.editMarkers.forEach((m) => m.remove()); Z.editMarkers = []; Z.edit = null; zRender();
}
function zStartEdit(i) {
  if (Z.draft) zCancelDraw();
  if (Z.edit != null) zStopEdit();
  zEnsureMap(); Z.edit = i;
  const z = Z.list[i];
  z.poly.forEach((p, k) => {
    const m = L.marker(p, { draggable: true, icon: L.divIcon({ className: "", html: '<div class="zv"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }), keyboard: false }).addTo(Z.map);
    m.on("drag", () => { const ll = m.getLatLng(); z.poly[k] = [+ll.lat.toFixed(6), +ll.lng.toFixed(6)]; Z.layers[i]?.setLatLngs(z.poly); });
    m.on("dragend", () => { zSave(); zRenderList(); });
    m.on("dblclick", () => { if (z.poly.length > 3) { z.poly.splice(k, 1); zSave(); zStartEdit(i); } });
    Z.editMarkers.push(m);
  });
  // o "+" no meio de cada lado cria um ponto novo ali (para dar a curva certa a uma rua ou divisa)
  z.poly.forEach((a, k) => {
    const b = z.poly[(k + 1) % z.poly.length];
    const mid = L.marker([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], { icon: L.divIcon({ className: "", html: '<div class="zm" title="Adicionar ponto aqui"></div>', iconSize: [14, 14], iconAnchor: [7, 7] }), keyboard: false }).addTo(Z.map);
    mid.on("click", (e) => { L.DomEvent.stopPropagation(e); const ll = mid.getLatLng(); z.poly.splice(k + 1, 0, [+ll.lat.toFixed(6), +ll.lng.toFixed(6)]); zSave(); zStartEdit(i); });
    Z.editMarkers.push(mid);
  });
  $("z-help").textContent = `Editando "${z.name}": arraste os círculos cheios para mover os pontos; clique num "+" para criar um ponto novo no meio daquele lado; duplo clique num ponto o remove.`;
  zRenderList();
}

// ---- lista de zonas
const zActive = () => Z.list.filter((z) => z.active !== false);
const zHas = (z, label) => z.labels.some((l) => crewKey(l) === crewKey(label));
const zPresent = () => new Set(presentDrivers().map((d) => crewKey(d.label)));
function zTaken(label, except) { return Z.list.findIndex((z, i) => i !== except && zHas(z, label)); }
// A contagem percorre todas as entregas: fica guardada até o contorno, a faixa de borda ou a lista mudarem.
const zCounts = new WeakMap();
function zCount(z) {
  const sig = `${z.edge}|${z.poly}`, hit = zCounts.get(z);
  if (hit && hit.pts === Z.pts && hit.sig === sig) return hit.count;
  let n = 0, ped = 0;
  const bp = state.cfg.pedestrian_polygon || [];
  for (const p of Z.pts) {
    if (!zInside(p, z.poly, z.edge)) continue;
    if (bp.length && zInside(p, bp, state.cfg.pedestrian_edge_m || 80)) ped++; else n++;
  }
  const count = { n, ped };
  zCounts.set(z, { pts: Z.pts, sig, count });
  return count;
}
function zRenderList() {
  const today = new Map();   // um nome por pessoa, mesmo repetida na lista
  for (const d of parseDrivers()) if (!today.has(crewKey(d.label))) today.set(crewKey(d.label), d.label);
  const names = [...today.values()];
  const box = $("zlist"); box.replaceChildren();
  Z.list.forEach((z, i) => {
    const c = zcolor(i), id = `zc-${i}`;
    const name = el("input", { type: "text", id: `${id}-name`, value: z.name, maxlength: "60", "aria-label": `Nome da zona ${i + 1}` });
    name.addEventListener("input", () => {
      const before = zName(z, i); z.name = name.value; const after = zName(z, i), swap = (n) => (n === before ? after : n);
      Z.rules = Z.rules.map((r) => ({ ...r, pair: r.pair.map(swap), to: swap(r.to) }));       // as trocas feitas na conferência seguem o nome
      zSave(); zDrawPolygons(); zSummary();
    });
    const profile = el("select", { id: `${id}-profile`, "aria-label": `Como atende ${z.name || `zona ${i + 1}`}` },
      el("option", { value: "moto" }, "Moto: chega no ponto de chegada"), el("option", { value: "pe" }, "A pé: termina na última entrega"));
    profile.value = z.profile;
    profile.addEventListener("change", () => { z.profile = profile.value; zSave(); zRender(); });
    const start = zStartPicker(`${id}-start`, z, z.poly, z.edge, "Ponto de partida desta zona", z.profile === "pe" ? "Padrão: a parada mais central da zona" : "Padrão: o ponto de partida geral");
    const edge = el("input", { type: "number", id: `${id}-edge`, min: "0", max: "500", step: "10", value: String(z.edge || 0) });
    edge.addEventListener("input", () => { z.edge = Math.max(0, Math.min(500, parseFloat(edge.value) || 0)); zSave(); zFillInfo(); });
    const margin = el("input", { type: "number", id: `${id}-parity`, min: "0", max: "200", step: "10", value: String(z.parity_m) });
    margin.addEventListener("input", () => { z.parity_m = Math.max(0, Math.min(200, parseFloat(margin.value) || 0)); zSave(); });
    // quem atende: chips dos escolhidos (tocar tira) e uma lista para adicionar, em vez de uma caixa por entregador
    const who = el("fieldset", { class: "zwho" }, el("legend", {}, "Quem atende nesta zona"));
    const chosen = names.filter((nm) => zHas(z, nm));
    const free = names.filter((nm) => zTaken(nm, i) < 0 && !zHas(z, nm));
    // quem saiu da lista também vira chip: sem isso não dá para tirar da zona
    const missing = z.labels.filter((l, at) => !today.has(crewKey(l)) && z.labels.findIndex((x) => crewKey(x) === crewKey(l)) === at);
    const chip = (label, gone) => {
      const b = el("button", { type: "button", class: gone ? "zchip warnline" : "zchip", "aria-label": `Tirar ${label} desta zona` }, label, gone ? " (fora da lista) ×" : " ×");
      b.addEventListener("click", () => { z.labels = z.labels.filter((l) => crewKey(l) !== crewKey(label)); zSave(); zRender(); });
      return b;
    };
    if (chosen.length || missing.length) who.append(el("div", { class: "zchips" }, ...chosen.map((l) => chip(l, false)), ...missing.map((l) => chip(l, true))));
    if (!names.length) who.append(el("p", { class: "hint" }, "Cadastre os entregadores acima para escolher."));
    else {
      const add = el("select", { id: `${id}-add`, "aria-label": `Adicionar entregador a ${z.name || `zona ${i + 1}`}` },
        el("option", { value: "" }, free.length ? "Adicionar entregador…" : "Nenhum entregador livre"), ...free.map((nm) => el("option", { value: nm }, nm)));
      add.disabled = !free.length;
      add.addEventListener("change", () => {
        if (!add.value) return;
        z.labels = [...z.labels, add.value]; zSave(); zRender();
        document.getElementById(`${id}-add`)?.focus();
      });
      who.append(add, el("p", { class: "hint" }, "Quem já está em outra zona não aparece na lista."));
    }
    if (missing.length) who.append(el("p", { class: "hint warnline" }, "Quem está fora da lista de entregadores não é usado. Toque no nome para tirar da zona."));
    const info = el("p", { class: "zinfo hint", id: `${id}-info`, role: "status" });
    const del = el("button", { type: "button", class: "ghost danger" }, "Remover zona");
    twoStep(del, "Confirmar: remover", () => { if (Z.edit != null) zStopEdit(); Z.list.splice(i, 1); zSave(); zRender(); announce("Zona removida"); });
    box.append(el("article", { class: "zcard", style: `--zc:${c}`, "data-i": String(i) },
      el("div", { class: "zhead" }, el("span", { class: "zsw", "aria-hidden": "true" }), name),
      el("div", { class: "zgrid" },
        el("div", { class: "field" }, el("label", { for: `${id}-profile` }, "Como atende"), profile),
        start),
      ...(z.profile === "moto" ? [el("p", { class: "hint" }, "Entregador que informa o próprio endereço sai de casa, não deste ponto.")] : []),
      who,
      ...(Z.parity ? [el("div", { class: "field" }, el("label", { for: `${id}-parity` }, "Margem par/ímpar na divisa (m)"), margin,
        el("span", { class: "hint" }, "Ruas até essa distância do contorno têm cada lado juntado numa zona. 0 = não mexer nesta zona."))] : []),
      el("details", { class: "zadv" }, el("summary", {}, "Avançado"),
        el("div", { class: "field" }, el("label", { for: `${id}-edge` }, "Faixa de borda (m)"), edge,
          el("span", { class: "hint" }, "Entregas até essa distância do contorno também entram na zona. Útil porque o endereço é a rua, e a rua pode ficar do outro lado da linha. 0 = só o que está dentro."))),
      info,
      el("div", { class: "actions tight" },
        el("button", { type: "button", class: "ghost", onclick: () => { zEnsureMap(); Z.map.fitBounds(L.polygon(z.poly).getBounds(), { padding: [20, 20] }); } }, "Ver no mapa"),
        el("button", { type: "button", class: "ghost", "aria-pressed": String(Z.edit === i), onclick: () => (Z.edit === i ? zStopEdit() : zStartEdit(i)) }, Z.edit === i ? "Concluir edição" : "Editar contorno"),
        del)));
  });
  zFillInfo(); zSummary();
}
function zFillInfo() {
  const here = zPresent();
  Z.list.forEach((z, i) => {
    const info = document.getElementById(`zc-${i}-info`); if (!info) return;
    const parts = [], on = z.active !== false, came = new Set(z.labels.map(crewKey).filter((k) => here.has(k))).size;
    if (!on) parts.push("Desmarcada hoje: as entregas vão para o restante");
    else if (!z.labels.length) parts.push(Z.require ? "Escolha ao menos um entregador: sem isso o cálculo não roda" : "Sem entregador: vira uma rota própria");
    else if (!came) parts.push("Ninguém veio hoje: as entregas vão para o restante");
    if (Z.pts.length) {
      const { n, ped } = zCount(z);
      parts.push(`${n} entrega${n === 1 ? "" : "s"} da lista de hoje dentro desta zona` + (on && came > 1 ? `, divididas entre ${came} entregadores` : ""));
      if (ped) parts.push(`${ped} delas estão na zona a pé do Centro e ficam com o entregador a pé`);
      if (on && (came || !z.labels.length) && n / Math.max(came, 1) > 90) parts.push("muita entrega por entregador: considere mais gente nesta zona");
    } else parts.push("Carregue a lista do dia para ver quantas entregas caem aqui.");
    const text = parts.join(" · ") + ".";
    if (info.textContent !== text) info.textContent = text;
    info.classList.toggle("warnline", on && !z.labels.length && Z.require);
  });
}
// Zonas marcadas em que nunca se definiu ninguém: com a exigência ligada, o cálculo fica bloqueado e a tela diz qual é.
function zonesIncomplete() {
  if (!Z.require) return [];
  return zActive().filter((z) => !z.labels.length).map((z) => z.name.trim() || "sem nome");
}
// ---- "Zonas de hoje": quais zonas salvas valem neste dia. Chamada por updatePlan (não chame updatePlan daqui).
function zRenderToday() {
  const today = new Map();
  for (const d of parseDrivers()) if (!today.has(crewKey(d.label))) today.set(crewKey(d.label), d.label);
  const here = zPresent(), list = $("z-today-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.i : null;
  const walkerOn = $("ped-on").checked && state.cfg.pedestrian !== false;
  const who = (label) => { const k = crewKey(label); return !today.has(k) ? `${label} (fora da lista)` : here.has(k) ? today.get(k) : `${today.get(k)} (ausente)`; };
  show("z-today", Z.list.length > 0);
  list.replaceChildren(...Z.list.map((z, i) => {
    const on = z.active !== false, info = [];
    if (state.job && Z.pts.length) {
      const { n, ped } = zCount(z), total = n + (walkerOn ? 0 : ped);
      info.push(`${total} entrega${total === 1 ? "" : "s"}`);
    }
    if (z.labels.length) info.push(z.labels.map(who).join(", "));
    if (!on) info.push("vão para o restante");
    else if (!z.labels.length) info.push(Z.require ? "sem entregador: escolha quem atende" : "sem entregador: vira uma rota própria");
    else if (!z.labels.some((l) => here.has(crewKey(l)))) info.push("ninguém veio: vão para o restante");
    const box = el("input", { type: "checkbox", "data-i": String(i), "aria-label": `Usar hoje a zona ${zName(z, i)}`, "aria-describedby": `zt-${i}` });
    box.checked = on;
    box.addEventListener("change", () => { z.active = box.checked; zSave(); });
    return el("li", {}, el("label", { class: "check" }, box,
      el("span", {}, el("strong", {}, zName(z, i)), el("span", { class: "muted", id: `zt-${i}` }, info.join(" · ")))));
  }));
  if (focused != null) list.querySelector(`input[data-i="${focused}"]`)?.focus();
  const n = Z.list.length, a = zActive().length;
  const k = new Set(zActive().flatMap((z) => z.labels.map(crewKey)).filter((key) => here.has(key))).size;
  const inside = `${k} entregador${k === 1 ? "" : "es"} nelas`;
  $("zones-summary").textContent = !n ? "nenhuma"
    : !a ? `${n} zona${n > 1 ? "s" : ""} salva${n > 1 ? "s" : ""} · nenhuma marcada hoje`
    : a < n ? `${a} de ${n} zonas hoje · ${inside}` : `${n} zona${n > 1 ? "s" : ""} · ${inside}`;
  zFillInfo();
}
function zSetAll(active) {
  Z.list.forEach((z) => (z.active = active)); zSave();
  announce(active ? "Todas as zonas marcadas para hoje" : "Nenhuma zona marcada: tudo vai para o restante");
}
function zSummary() {
  if (state.cfg) updatePlan();
}
function zRender() { if (Z.map) zDrawPolygons(); zRenderList(); if (!Z.draft) zSetMode(false); }

// ---- conferência: ruas na divisa, lado, destino proposto (o servidor calcula com a lista de hoje)
let zSidesTimer = null, zSidesSeq = 0;
function zSidesSoon() { clearTimeout(zSidesTimer); zSidesTimer = setTimeout(zSides, 700); }
const zDest = (n) => n || "fora das zonas";
async function zSides() {
  const box = $("z-sides"), seq = ++zSidesSeq;
  if (!Z.parity || !zActive().length || !state.job) { box.hidden = true; box.replaceChildren(); return; }
  let rows;
  try {
    rows = (await api(`/api/jobs/${state.job}/divisa`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      depot: { address: "" }, drivers: [], pedestrian: { enabled: $("ped-on").checked && state.cfg.pedestrian !== false },
      zones: zonesPayload().map((z) => ({ ...z, drivers: [], start: {} })), side_rules: Z.rules,
    }) })).rows;
  } catch (e) { if (seq === zSidesSeq) { box.hidden = false; box.replaceChildren(el("p", { class: "hint warnline" }, `Não consegui montar a lista das ruas na divisa: ${e.message}`)); } return; }
  if (seq !== zSidesSeq) return;
  const est = rows.filter((r) => r.estimated).length;
  const open = box.querySelector("details")?.open ?? rows.length <= 12;
  box.hidden = false;
  box.replaceChildren(el("details", { class: "zsides" },
    el("summary", {}, `Ruas na divisa: ${rows.length ? `${rows.length} lado${rows.length > 1 ? "s" : ""} de rua` : "nenhuma"}${est ? ` · ${est} com posição estimada` : ""}`),
    ...(est ? [el("p", { class: "hint" }, "Posição estimada: o mapa não tem referência daquele lado da rua. Confira essas primeiro.")] : []),
    el("ul", {}, ...[...rows].sort((a, b) => b.estimated - a.estimated || a.street.localeCompare(b.street, "pt-BR")).map((r, k) => {
      const side = r.parity === "par" ? "pares" : "ímpares";
      const sel = el("select", { id: `zs-${k}`, "aria-label": `Para onde vão os ${side} de ${r.street}` },
        el("option", { value: "auto" }, r.auto ? `Automático: ${zDest(r.to)}` : "Voltar ao automático"),
        ...r.pair.map((n, j) => el("option", { value: String(j) }, `Sempre ${zDest(n)}`)));
      sel.value = r.auto ? "auto" : String(r.pair.indexOf(r.to));
      sel.addEventListener("change", () => {
        const same = (x) => x.key === r.key && x.parity === r.parity && r.pair.every((n) => x.pair.includes(n));
        Z.rules = Z.rules.filter((x) => !same(x));
        if (sel.value !== "auto") Z.rules.push({ key: r.key, parity: r.parity, pair: r.pair, to: r.pair[+sel.value] });
        zSave(); announce(`${r.street}, ${side}: ${sel.options[sel.selectedIndex].text}`);
      });
      return el("li", {}, el("span", {}, el("strong", {}, r.street), ` · ${side} · ${r.deliveries} entrega${r.deliveries === 1 ? "" : "s"} · divisa ${r.pair.map(zDest).join(" / ")}`,
        ...(r.estimated ? [el("span", { class: "approx" }, " ", icon("alert"), " posição estimada")] : [])), sel);
    }))));
  box.querySelector("details").open = open;
}

// ---- antes de calcular: quantas entregas caem em cada zona, no Centro e fora delas (o servidor conta)
let zSplitTimer = null, zSplitKey = "";
function zSplitSoon() { clearTimeout(zSplitTimer); zSplitTimer = setTimeout(zSplit, 600); }
async function zSplit() {
  const box = $("z-split");
  if (!zActive().length || !state.job || !state.okCount || !state.cfg) { zSplitKey = ""; box.hidden = true; return; }
  const present = presentDrivers(), zones = zonesPayload();
  const body = JSON.stringify({
    depot: { address: "" }, drivers: present.map(({ label }) => ({ label })), parity: Z.parity, side_rules: Z.rules,
    pedestrian: { enabled: $("ped-on").checked && state.cfg.pedestrian !== false },
    zones: zones.map((z) => ({ ...z, start: {} })),
  });
  const key = `${state.job}|${state.ingestSeq}|${Z.require}|${$("balance").value}|${parseDrivers().length}|${body}`;
  if (key === zSplitKey) return;
  zSplitKey = key;
  let p;
  try { p = await api(`/api/jobs/${state.job}/previa`, { method: "POST", headers: { "Content-Type": "application/json" }, body }); }
  catch { zSplitKey = ""; box.hidden = true; return; }
  if (key !== zSplitKey) return;
  const left = [...p.zones];   // o servidor não devolve as zonas em que ninguém veio: casa pelo nome
  const parts = [...zones.map((z) => {
    if (z.absent) return `${z.name}: ninguém veio`;
    const at = left.findIndex((x) => x.name === z.name);
    const [found] = at < 0 ? [] : left.splice(at, 1);
    return found ? `${z.name}: ${found.deliveries}${found.couriers ? "" : " (sem entregador)"}` : z.name;
  }), ...(p.centro ? [`Centro a pé: ${p.centro}`] : [])];
  box.hidden = false;
  box.replaceChildren(el("p", { class: "hint" }, `Divisão prevista · ${parts.join(" · ")}`), zRestLine(p.outside, present, zones));
}
// Quem pode levar o restante: qualquer moto presente, com ou sem zona.
function zRestLine(count, present, zones) {
  const walkers = new Set(zones.filter((z) => z.profile === "pe").flatMap((z) => z.drivers));
  const n = `${count} entrega${count === 1 ? "" : "s"}`;
  if (!count) return el("p", { class: "hint" }, "Restante: nenhuma entrega.");
  if (!present.length && !zonesAlone()) return el("p", { class: "hint warnline" }, icon("alert"), ` Restante: ${n}, sem nenhuma moto presente. ${noCourierText()}`);
  if (!present.some((_, i) => !walkers.has(i))) return el("p", { class: "hint warnline" }, icon("alert"), ` Restante: ${n}, sem nenhuma moto presente. `
    + (Z.require ? "Com a exigência de entregador ligada, o cálculo não roda: marque ou acrescente um entregador de moto."
      : `${count > 1 ? "Viram" : "Vira"} uma rota só: marque ou acrescente um entregador de moto, ou desenhe zonas para ${count > 1 ? "elas" : "ela"}.`));
  const free = [...new Set(present.filter((d) => !zActive().some((z) => zHas(z, d.label))).map((d) => d.label))];
  const zoned = zones.some((z) => z.profile !== "pe" && z.drivers.length);
  const and = (a) => (a.length > 1 ? `${a.slice(0, -1).join(", ")} e ${a[a.length - 1]}` : a[0]);
  const first = free.slice(0, 3), more = free.length - first.length;
  const even = parseFloat($("balance").value) > 0;   // em 0% não há redistribuição para quem tem folga
  const slack = even && zoned;
  const who = !free.length ? (zoned ? (even ? "quem tiver folga nas zonas" : "as motos das zonas, por proximidade") : "")
    : more ? `${and([...first, `mais ${more}`])}${slack ? ", e quem tiver folga" : ""}`
    : and(slack ? [...first, "quem tiver folga"] : first);
  return el("p", { class: "hint" }, `Restante: ${n}${who ? `, entre ${who}` : ""}`);
}

// ---- usado por app.js
const zName = (z, i) => z.name.trim() || `Zona ${i + 1}`;
// Só as zonas marcadas; os entregadores são posições na lista dos presentes (presentDrivers). O mesmo nome em duas
// linhas entra com as duas: senão a segunda contaria como moto sem zona.
function zonesPayload() {
  const present = presentDrivers().map((d) => crewKey(d.label));
  return Z.list.map((z, i) => {
    if (z.active === false) return null;
    const keys = new Set(z.labels.map(crewKey)), drivers = present.flatMap((k, at) => (keys.has(k) ? [at] : []));
    return { name: zName(z, i), parity_m: z.parity_m, polygon: z.poly, profile: z.profile, drivers, absent: z.labels.length > 0 && !drivers.length, start: zStartPayload(z), edge_m: z.edge || 0 };
  }).filter(Boolean);
}

async function zonesInit(oldCentro) {
  const fromServer = await zLoad();
  Z.ready = fromServer; Z.failed = !fromServer;   // com a reserva do navegador os ajustes vêm incompletos: não dá para comparar
  zonesLoaded();
  if (oldCentro && !Z.centro.start) { Z.centro.start = oldCentro; zSave(); }      // saída do Centro guardada pela versão anterior
  $("z-require").checked = Z.require;
  $("z-require").addEventListener("change", () => { Z.require = $("z-require").checked; zSave(); zRenderList(); });
  zRenderCentro();
  $("ped-name").value = Z.centro.name;
  $("ped-name").addEventListener("input", () => { Z.centro.name = $("ped-name").value; zSave(); });
  $("z-all").addEventListener("click", () => zSetAll(true));
  $("z-none").addEventListener("click", () => zSetAll(false));
  $("z-parity").checked = Z.parity;
  $("z-parity").addEventListener("change", () => { Z.parity = $("z-parity").checked; zSave(); zRenderList(); });
  $("ped-on").addEventListener("change", zSidesSoon);
  const box = $("zones-box");
  zSetMode(false); zRenderList();
  box.addEventListener("toggle", () => {
    if (!box.open) return;
    zEnsureMap(); zDrawPolygons();
    setTimeout(() => { Z.map.invalidateSize(); if (Z.job !== state.job || (!Z.stopLayer && Z.stops.length)) zLoadStops().then(zRenderList); else if (Z.pts.length && !Z.fitted) { Z.fitted = true; Z.map.fitBounds(L.latLngBounds(Z.pts), { padding: [20, 20] }); } }, 50);
  });
  $("z-new").addEventListener("click", zStartDraw);
  $("z-view").addEventListener("click", zFromView);
  $("z-finish").addEventListener("click", zFinishDraw);
  $("z-center").addEventListener("click", () => zAddPoint(Z.map.getCenter()));
  $("z-cancel").addEventListener("click", zCancelDraw);
  $("z-undo").addEventListener("click", () => { if (Z.draft && Z.draft.pts.length) { Z.draft.pts.pop(); zDraftDraw(); } });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && Z.draft) zCancelDraw(); });
  let t; $("drivers").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { zRenderList(); zSidesSoon(); }, 400); });   // nomes mudaram: refaz as escolhas
  if (Z.list.length) box.open = false;
  if (state.job) zonesOnIngest();
}
