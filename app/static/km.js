"use strict";
// Relatório de km por entregador (regras em app/kmlog.py): registra o km planejado do dia, salvo no servidor em
// data/km.json, e mostra o resumo do período escolhido. Só km planejado pelo app, não o rodado de fato.
const K = { dates: "", seq: 0, today: false };
// O que o registro guarda de um resultado: outro cálculo, parada movida ou outro nome numa rota mudam a assinatura.
const kmSig = (r) => JSON.stringify([r?.calculated_at, r?.drivers.map((d) => [d.label, d.unassigned, d.km, d.deliveries, d.count])]);
// O último registro, preso à lista em que foi feito: {job, date, sig, text}. Sobrevive a um recarregamento da página.
const KM_REG_KEY = "distribuidor.km.registro.v1";
function kmRegistered() { try { return JSON.parse(sessionStorage.getItem(KM_REG_KEY)); } catch { return null; } }
function kmForget() {
  try { sessionStorage.removeItem(KM_REG_KEY); } catch {}
  $("km-status").textContent = ""; $("km-status").classList.remove("warnline");
}

const kmPad = (n) => String(n).padStart(2, "0");
const kmIso = (d) => `${d.getFullYear()}-${kmPad(d.getMonth() + 1)}-${kmPad(d.getDate())}`;
const kmBr = (iso) => { const [y, m, d] = iso.split("-"); return `${d}/${m}/${y}`; };
const kmNum = (v, digits = 1) => (v == null ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits }));

// Período em datas AAAA-MM-DD pelo relógio do navegador; "tudo" não limita.
function kmRange(period) {
  const now = new Date(), back = (n) => kmIso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - n));
  if (period === "7") return { de: back(6), ate: kmIso(now) };
  if (period === "30") return { de: back(29), ate: kmIso(now) };
  if (period === "mes") return { de: kmIso(new Date(now.getFullYear(), now.getMonth(), 1)), ate: kmIso(now) };
  return { de: null, ate: null };
}

const kmQuery = () => {
  const { de, ate } = kmRange($("km-period").value), q = new URLSearchParams();
  if (de) q.set("de", de);
  if (ate) q.set("ate", ate);
  const s = q.toString();
  return s ? `?${s}` : "";
};

function kmMsg(text, warn = false) {
  const m = $("km-msg"); m.textContent = text; m.classList.toggle("warnline", warn);
}

function kmSetRegisterLabel() {
  $("km-register").textContent = K.today ? "Atualizar o registro de hoje" : "Registrar o dia no relatório de km";
}

function kmRender(r) {
  const body = $("km-table").tBodies[0], foot = $("km-table").tFoot;
  const n = r.days;
  $("km-summary").textContent = n ? `${n} dia${n > 1 ? "s" : ""} registrado${n > 1 ? "s" : ""}` : "nenhum dia registrado";
  const num = (v, digits) => el("td", { class: "num" }, kmNum(v, digits));
  if (!r.drivers.length) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: 8 }, "Nenhum dia registrado ainda.")));
    foot.replaceChildren();
  } else {
    body.replaceChildren(...r.drivers.map((d) => el("tr", {},
      el("th", { scope: "row" }, d.name, ...(d.estimated_days > 0 ? [" ", el("span", {
        class: "chip warn", title: `${d.estimated_days} dia${d.estimated_days > 1 ? "s" : ""} com km estimado em linha reta`,
      }, "estimado")] : [])),
      el("td", { class: "num" }, String(d.days)), num(d.km, 1), num(d.days ? d.km_per_day : null, 1),
      el("td", { class: "num" }, String(d.deliveries)), num(d.km_per_delivery, 2),
      num(d.home.days ? d.home.km_per_day : null, 1), num(d.point.days ? d.point.km_per_day : null, 1))));
    const t = r.total;
    foot.replaceChildren(el("tr", {},
      el("th", { scope: "row" }, "Total"),
      el("td", { class: "num" }, String(r.days)), num(t.km, 1), num(r.days ? t.km / r.days : null, 1),
      el("td", { class: "num" }, String(t.deliveries)), num(t.deliveries ? t.km / t.deliveries : null, 2),
      el("td", { class: "num" }, "—"), el("td", { class: "num" }, "—")));
  }
  $("km-total").textContent = r.drivers.length
    ? `Total no período: ${kmNum(r.total.km, 1)} km em ${r.days} dia${r.days > 1 ? "s" : ""}, ${r.total.deliveries} entrega${r.total.deliveries === 1 ? "" : "s"}.`
    : "";
  const est = $("km-estimated");
  est.hidden = !(r.estimated_days > 0);
  if (!est.hidden) est.textContent = `${r.estimated_days} dia${r.estimated_days > 1 ? "s" : ""} com km estimado em linha reta, sem o mapa de ruas: não compare com os demais.`;

  // datas registradas: só reconstrói a lista quando ela muda (mantém a escolha e o foco)
  const estimated = new Set(r.dates.filter((d) => d.estimated).map((d) => d.date));
  const dates = r.dates.map((d) => d.date).sort().reverse(), sig = dates.map((d) => d + (estimated.has(d) ? "*" : "")).join(",");
  const sel = $("km-day");
  if (sig !== K.dates) {
    const keep = sel.value;
    sel.replaceChildren(...(dates.length ? dates.map((d) => el("option", { value: d }, kmBr(d) + (estimated.has(d) ? " (estimado)" : ""))) : [el("option", { value: "" }, "Nenhum dia registrado")]));
    if (dates.includes(keep)) sel.value = keep;
    K.dates = sig;
  }
  sel.disabled = !dates.length;
  $("km-remove").disabled = !dates.length; $("km-forget").disabled = !dates.length;
  $("km-csv").setAttribute("href", `/api/km.csv${kmQuery()}`);
}

async function kmRefresh() {
  const seq = ++K.seq;
  try {
    const r = await api(`/api/km${kmQuery()}`);
    if (seq !== K.seq) return false;   // outra consulta saiu depois: vale a mais recente
    kmRender(r);
    kmMsg("");
    // "hoje" olha o histórico inteiro do período, que sempre inclui hoje
    K.today = r.dates.some((d) => d.date === kmIso(new Date()));
    kmSetRegisterLabel();
    return true;
  } catch (e) {
    if (seq === K.seq) kmMsg(`Não consegui ler o relatório de km (${e.message}).`, true);
    return false;
  }
}

async function kmRegister() {
  const btn = $("km-register"), st = $("km-status");
  if (!state.job) { st.textContent = "Calcule as rotas antes de registrar o dia."; return; }
  btn.disabled = true;
  const job = state.job, sig = kmSig(state.result);
  try {
    const r = await post(`/api/jobs/${job}/km`, {});
    const t = r.saved_at.slice(11, 16), who = `${r.rows} entregador${r.rows === 1 ? "" : "es"}`;
    const text = `Registrado: ${who} em ${r.date.slice(8, 10)}/${r.date.slice(5, 7)} às ${t}.`
      + (r.skipped > 0 ? ` ${r.skipped} rota${r.skipped > 1 ? "s" : ""} sem entregador ficaram de fora.` : "");
    if (state.job === job) {   // apagado no meio do pedido: os nomes não voltam para o navegador
      st.textContent = text; st.classList.remove("warnline");
      try { sessionStorage.setItem(KM_REG_KEY, JSON.stringify({ job, date: r.date, sig, text })); } catch {}
      announce(text);
    }
    await kmRefresh();
  } catch (e) {
    if (state.job === job) { st.textContent = e.message; st.classList.add("warnline"); }
  } finally { btn.disabled = false; }
}

// Chamada por renderResult: o botão vale para o resultado atual. Se o dia foi registrado com outro resultado ou
// com outro nome numa rota, o aviso pede para registrar de novo. O registro de outra lista não aparece.
// Num job restaurado é chamada antes de kmInit, o que é seguro: só usa o DOM, state e sessionStorage.
function kmOnResult() {
  $("km-register").disabled = false;
  const reg = kmRegistered(), st = $("km-status");
  const mine = reg?.job === state.job, changed = mine && kmSig(state.result) !== reg.sig;
  st.textContent = !mine ? "" : changed ? "As rotas mudaram depois do registro: registre o dia de novo." : reg.text;
  st.classList.toggle("warnline", changed);
}

function kmInit() {
  $("km-register").addEventListener("click", kmRegister);
  $("km-period").addEventListener("change", kmRefresh);
  twoStep($("km-remove"), "Confirmar: remover este dia", async () => {
    const day = $("km-day").value;
    if (!day) return;
    try { await api(`/api/km/${encodeURIComponent(day)}`, { method: "DELETE" }); }
    catch (e) { kmMsg(`Não consegui remover o dia ${kmBr(day)} (${e.message}).`, true); return; }
    if (kmRegistered()?.date === day) kmForget();
    if (await kmRefresh()) { kmMsg(`Dia ${kmBr(day)} removido do relatório.`); announce(`Dia ${kmBr(day)} removido do relatório`); }
  });
  twoStep($("km-forget"), "Confirmar: esquecer o histórico", async () => {
    try { await api("/api/km", { method: "DELETE" }); }
    catch (e) { kmMsg(`Não consegui apagar o histórico (${e.message}).`, true); return; }
    kmForget();
    if (await kmRefresh()) { kmMsg("Histórico de km apagado."); announce("Histórico de km apagado"); }
  });
  return kmRefresh();
}
