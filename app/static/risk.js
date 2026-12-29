"use strict";
// Zonas de risco (regras em app/riskzones.py): áreas desenhadas ou ruas onde não se entrega. Ficam salvas no
// servidor, em data/zonas-risco.json (ao lado do executável). O app não traz nenhuma pronta.
const R = { list: [], border: 75, map: null, layers: [], stopLayer: null, draft: null, fitted: false, timer: null };
const RISK_COLOR = "#b91c1c";
const rToday = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
const rDate = (iso) => (iso ? iso.split("-").reverse().join("/") : "");
const rExpired = (z) => !!z.until && z.until < rToday();
const rName = (z, i) => z.name.trim() || (z.kind === "rua" ? z.street.trim() : `Área de risco ${i + 1}`);

async function riskLoad() {
  try {
    const r = await api("/api/zonas-risco");
    R.list = (r.zones || []).map(({ expired, ...z }) => z); R.border = r.border_m || 75; R.ready = true; R.failed = false;
  } catch { R.list = []; R.failed = true; }
}

// Salva e, com uma lista aberta, confere de novo as entregas do dia (as decisões da revisão ficam).
function riskSave(msg) {
  updatePlan();
  clearTimeout(R.timer);
  R.timer = setTimeout(async () => {
    const note = $("r-save");
    try {
      await api("/api/zonas-risco", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ zones: R.list }) });
      note.textContent = "Zonas de risco salvas no arquivo data/zonas-risco.json."; note.classList.remove("warnline");
    } catch (e) { note.textContent = `Não consegui salvar as zonas de risco (${e.message}).`; note.classList.add("warnline"); return; }
    if (state.job) {
      try { await post(`/api/jobs/${state.job}/risco`, {}); await refresh(); } catch { /* a lista ainda está sendo lida: vale no cálculo */ }
    }
    if (msg) announce(msg);
  }, 400);
}

// ---- mapa
function riskEnsureMap() {
  if (R.map) return;
  R.map = L.map("rmap", { preferCanvas: true, maxZoom: 18, doubleClickZoom: false });
  addBasemap(R.map); touchGuard(R.map, $("rmap"));
  R.map.setView([-30.03, -51.2], 11);
  R.map.on("click", (e) => riskAddPoint(e.latlng));
}
function riskDraw() {
  if (!R.map) return;
  R.layers.forEach((l) => l.remove()); R.layers = [];
  R.list.forEach((z, i) => {
    if (z.kind !== "area") return;
    const off = !z.active || rExpired(z);
    R.layers.push(L.polygon(z.poly, { color: RISK_COLOR, weight: 2, dashArray: off ? "4 6" : null, fillOpacity: off ? 0.03 : 0.18 })
      .bindTooltip(`${rName(z, i)}${off ? " (não vale hoje)" : ""}`, { sticky: true }).addTo(R.map));
  });
}
async function riskStops() {
  if (R.stopLayer) { R.stopLayer.remove(); R.stopLayer = null; }
  if (!state.job || !R.map) return;
  let list;
  try { list = await api(`/api/jobs/${state.job}/stops`); } catch { return; }
  const pts = list.filter((s) => s.lat != null && ["ok", "risco", "revisar"].includes(s.status));
  R.stopLayer = L.layerGroup(pts.map((s) => L.circleMarker([s.lat, s.lon], {
    radius: 3, weight: 1, fillOpacity: 0.8, interactive: false,
    color: s.status === "risco" ? RISK_COLOR : s.status === "revisar" ? "#b45309" : "#475569" }))).addTo(R.map);
  if (pts.length && !R.fitted) { R.fitted = true; R.map.fitBounds(L.latLngBounds(pts.map((s) => [s.lat, s.lon])), { padding: [20, 20] }); }
}

// ---- desenhar uma área
function riskMode(drawing) {
  ["r-new"].forEach((id) => show(id, !drawing));
  ["r-finish", "r-undo", "r-center", "r-cancel"].forEach((id) => show(id, drawing));
  $("rmap").classList.toggle("drawing", drawing);
  $("r-help").textContent = drawing
    ? "Clique no mapa para marcar os cantos da área (no mínimo 3). Clique no primeiro ponto ou em Concluir para fechar. Só com o teclado: mova o mapa com as setas e use \"Adicionar ponto no centro do mapa\"."
    : "";
}
function riskDraftDraw() {
  const d = R.draft; d.layers.forEach((l) => l.remove()); d.layers = [];
  if (d.pts.length > 1) d.layers.push(L.polyline(d.pts, { color: RISK_COLOR, weight: 2, dashArray: "4 4", interactive: false }).addTo(R.map));
  d.pts.forEach((p, i) => d.layers.push(L.circleMarker(p, { radius: i === 0 ? 7 : 4, color: RISK_COLOR, fillColor: "#fff", fillOpacity: 1, weight: 2, interactive: false }).addTo(R.map)));
}
function riskStartDraw() { riskEnsureMap(); R.draft = { pts: [], layers: [] }; riskMode(true); }
function riskCancelDraw() { if (R.draft) { R.draft.layers.forEach((l) => l.remove()); R.draft = null; } riskMode(false); }
function riskAddPoint(latlng) {
  if (!R.draft) return;
  const p = [+latlng.lat.toFixed(6), +latlng.lng.toFixed(6)], d = R.draft;
  if (d.pts.length >= 3) {
    const a = R.map.latLngToContainerPoint(d.pts[0]), b = R.map.latLngToContainerPoint(latlng);
    if (Math.hypot(a.x - b.x, a.y - b.y) < 14) return riskFinishDraw();
  }
  d.pts.push(p); riskDraftDraw(); announce(`Ponto ${d.pts.length} marcado`);
}
function riskFinishDraw() {
  const d = R.draft;
  if (!d || d.pts.length < 3) { $("r-help").textContent = "Marque pelo menos 3 pontos para fechar a área."; return; }
  const poly = d.pts.slice(); riskCancelDraw();
  R.list.push({ name: `Área de risco ${R.list.filter((z) => z.kind === "area").length + 1}`, kind: "area", poly, street: "", bairro: "", num_from: null, num_to: null, side: "todos", until: null, active: true });
  riskRender(); riskSave("Área de risco criada. As entregas dentro dela saem do dia.");
  $("rlist").querySelector(".zcard:last-child input[type=text]")?.focus();
}

// ---- marcar uma rua
function riskAddStreet() {
  const err = $("r-street-err"), num = (id) => { const v = $(id).value.trim(); return v === "" ? null : Math.max(0, Math.min(99999, parseInt(v, 10))); };
  const street = $("r-street").value.trim(), from = num("r-from"), to = num("r-to");
  err.hidden = true;
  if (!street) { err.textContent = "Escreva o nome da rua."; err.hidden = false; return $("r-street").focus(); }
  if (from != null && to != null && from > to) { err.textContent = "O primeiro número precisa ser menor ou igual ao último."; err.hidden = false; return $("r-from").focus(); }
  R.list.push({ name: "", kind: "rua", poly: [], street, bairro: $("r-bairro").value.trim(), num_from: from, num_to: to, side: $("r-side").value, until: $("r-until").value || null, active: true });
  ["r-street", "r-bairro", "r-from", "r-to", "r-until"].forEach((id) => ($(id).value = "")); $("r-side").value = "todos";
  riskRender(); riskSave(`Rua ${street} marcada como zona de risco.`);
}
function riskStreetText(z) {
  const parts = [];
  if (z.num_from != null || z.num_to != null) parts.push(`números ${z.num_from ?? 0} a ${z.num_to ?? "o fim"}`);
  if (z.side !== "todos") parts.push(z.side === "par" ? "só pares" : "só ímpares");
  return `${z.street}${z.bairro ? `, ${z.bairro}` : ""} · ${parts.length ? parts.join(", ") : "rua inteira"}`;
}

// ---- lista
function riskRender() {
  riskDraw();
  const box = $("rlist"); box.replaceChildren();
  R.list.forEach((z, i) => {
    const id = `rz-${i}`, off = rExpired(z);
    const name = el("input", { type: "text", id: `${id}-name`, value: z.name || "", maxlength: "60", placeholder: rName(z, i), "aria-label": `Nome da zona de risco ${i + 1}` });
    name.addEventListener("input", () => { z.name = name.value; riskSave(); riskDraw(); riskSummary(); });
    const until = el("input", { type: "date", id: `${id}-until`, value: z.until || "" });
    until.addEventListener("change", () => { z.until = until.value || null; riskSave(); riskRender(); });
    const on = el("input", { type: "checkbox", id: `${id}-on` }); on.checked = z.active;
    on.addEventListener("change", () => { z.active = on.checked; riskSave(on.checked ? "Zona de risco ligada" : "Zona de risco desligada"); riskRender(); });
    const del = el("button", { type: "button", class: "ghost danger" }, "Remover");
    twoStep(del, "Confirmar: remover", () => { R.list.splice(i, 1); riskRender(); riskSave("Zona de risco removida"); });
    box.append(el("article", { class: "zcard rcard" + (off || !z.active ? " off" : ""), "data-i": String(i) },
      el("div", { class: "zhead" }, el("span", { class: "zsw", "aria-hidden": "true" }), name),
      el("p", { class: "hint" }, z.kind === "area" ? `Área desenhada · entregas a até ${R.border} m da linha vão para revisar` : `Rua: ${riskStreetText(z)}`),
      ...(off ? [el("p", { class: "hint warnline" }, icon("alert"), ` Vencida em ${rDate(z.until)}: não vale mais. Mude a data ou remova.`)] : []),
      el("div", { class: "zgrid" },
        el("div", { class: "field" }, el("label", { for: `${id}-until` }, "Vale até (opcional)"), until),
        el("label", { class: "check" }, on, " Valendo")),
      el("div", { class: "actions tight" },
        ...(z.kind === "area" ? [el("button", { type: "button", class: "ghost", onclick: () => { riskEnsureMap(); R.map.fitBounds(L.polygon(z.poly).getBounds(), { padding: [20, 20] }); } }, "Ver no mapa")] : []),
        del)));
  });
  riskSummary();
}
function riskSummary() {
  const now = R.list.filter((z) => z.active && !rExpired(z)).length, late = R.list.filter(rExpired).length;
  $("risk-summary").textContent = !R.list.length ? "nenhuma" : `${now} valendo${late ? ` · ${late} vencida${late > 1 ? "s" : ""}` : ""}`;
  $("r-empty").hidden = R.list.length > 0;
}

function riskOnIngest() { R.fitted = false; if ($("risk-box").open) riskStops(); }

async function riskInit() {
  await riskLoad();
  riskMode(false); riskRender(); updatePlan();
  const box = $("risk-box");
  box.addEventListener("toggle", () => {
    if (!box.open) return;
    riskEnsureMap(); riskDraw();
    setTimeout(() => { R.map.invalidateSize(); riskStops(); }, 50);
  });
  $("r-new").addEventListener("click", riskStartDraw);
  $("r-finish").addEventListener("click", riskFinishDraw);
  $("r-center").addEventListener("click", () => riskAddPoint(R.map.getCenter()));
  $("r-cancel").addEventListener("click", riskCancelDraw);
  $("r-undo").addEventListener("click", () => { if (R.draft && R.draft.pts.length) { R.draft.pts.pop(); riskDraftDraw(); } });
  $("r-add-street").addEventListener("click", riskAddStreet);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && R.draft) riskCancelDraw(); });
}
