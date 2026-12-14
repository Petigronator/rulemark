"use strict";
/* Rulemark front end: plain JS, no build step.
   Data flow: REST once for the first picture, then one websocket that pushes
   coalesced updates (at most ~20 per symbol per second, chosen by the server).
   All visible text comes from i18n.json (English and Hebrew). */

const LANGS = ["en", "he"];
const FRESH_LIMIT_S = 5; // after this long without any message the data is called stale

const state = {
  lang: LANGS.includes(localStorage.getItem("rulemark.lang")) ? localStorage.getItem("rulemark.lang") : "en",
  dict: {},
  status: null,
  rows: new Map(), // symbol -> latest snapshot from the server
  selected: null,
  view: "1m",
  session: null,
  loadedKey: null, // "SYMBOL|view" the chart currently shows
  explain: null,
  open: new Set(), // metric ids whose "how is this calculated?" is open
  lastMsg: 0,
  wsOpen: false,
  dirty: new Set(),
  cells: new Map(), // symbol -> {tr, price, change, ...}
  metricEls: new Map(), // metric id -> {value, how}
};

// ---------- text ----------

function t(key, params = {}) {
  const raw = state.dict[state.lang]?.[key] ?? state.dict.en?.[key] ?? key;
  return raw.replace(/\{(\w+)\}/g, (_, k) => (params[k] ?? `{${k}}`));
}
const hasText = (key) => key in (state.dict[state.lang] ?? {});

function applyI18n() {
  document.documentElement.lang = state.lang;
  document.documentElement.dir = state.lang === "he" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.getElementById("lang-toggle").textContent = t("lang.switch_to");
  const index = state.status?.index ?? "";
  const beta = document.getElementById("col-beta");
  beta.textContent = t("col.beta");
  beta.title = t("metric.beta", { index });
  document.getElementById("chart-title").textContent = selectedRow()
    ? t("chart.title", { symbol: state.selected, name: selectedRow().name }) : t("chart.loading");
  document.getElementById("metrics-title").textContent = t("metrics.title", { symbol: state.selected ?? "" });
  document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));
  renderSourceLabel();
}

// ---------- number formats ----------

const num = (v, d = 2) => (v == null ? t("metric.not_available") : v.toFixed(d));
const pct = (v, d = 1) => (v == null ? t("metric.not_available") : `${(v * 100).toFixed(d)}%`);
const signedPct = (v, d = 2) => (v == null ? t("metric.not_available") : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(d)}%`);
const FORMATS = {
  pct1: (v) => pct(v, 1), pct2: (v) => pct(v, 2), pct3: (v) => pct(v, 3),
  num2: (v) => num(v, 2), num4: (v) => num(v, 4), int: (v) => String(v),
  exp: (v) => v.toExponential(3), text: (v) => String(v),
};
// How each "how is this calculated?" input is shown.
const INPUT_FORMAT = {
  returns_used: "int", first_close: "num2", last_close: "num2", stdev_daily: "pct3",
  annualisation: "num4", window_days: "int", peak_price: "num2", peak_date: "text",
  trough_price: "num2", trough_date: "text", price: "num2", high_today: "num2",
  ticks_today: "int", covariance: "exp", market_variance: "exp", period: "int",
  atr: "num4", today_true_range: "num4", available: "int", needed: "int",
};
const fmtInput = (key, v) => (v == null ? t("metric.not_available") : FORMATS[INPUT_FORMAT[key] ?? "text"](v));

// ---------- metrics definitions ----------

const METRICS = [
  ...[10, 20, 30, 60].map((n) => ({
    id: `vol_${n}`, label: () => t("metric.vol", { n }), formula: () => t("formula.vol", { n }),
    get: (m) => m.vol[String(n)], fmt: "pct1",
  })),
  { id: "max_drawdown", get: (m) => m.max_drawdown, fmt: "pct1" },
  { id: "intraday_drawdown", get: (m) => m.intraday_drawdown, fmt: "pct2" },
  { id: "intraday_max_drawdown", get: (m) => m.intraday_max_drawdown, fmt: "pct2" },
  { id: "beta", label: () => t("metric.beta", { index: state.status?.index ?? "" }), get: (m) => m.beta, fmt: "num2" },
  { id: "atr_pct", get: (m) => m.atr_pct, fmt: "pct2" },
];
for (const m of METRICS) {
  m.label ??= () => t(`metric.${m.id}`);
  m.formula ??= () => t(`formula.${m.id}`);
}

// ---------- watchlist ----------

const selectedRow = () => state.rows.get(state.selected);

function buildTable() {
  const tbody = document.querySelector("#watch tbody");
  tbody.replaceChildren();
  state.cells.clear();
  for (const row of state.rows.values()) {
    const tr = document.createElement("tr");
    tr.className = "row";
    tr.tabIndex = 0;
    tr.dataset.symbol = row.symbol;
    const first = document.createElement("td");
    first.innerHTML = '<span class="sym"></span><span class="sym-name"></span>';
    first.querySelector(".sym").textContent = row.symbol;
    first.querySelector(".sym-name").textContent = row.name;
    if (row.is_index) {
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = t("watch.benchmark");
      first.appendChild(tag);
    }
    const cells = { tr };
    tr.appendChild(first);
    for (const key of ["price", "change", "vol10", "vol30", "mdd", "idd", "beta", "atr"]) {
      const td = document.createElement("td");
      td.className = "num";
      cells[key] = td;
      tr.appendChild(td);
    }
    tr.addEventListener("click", () => select(row.symbol));
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(row.symbol); } });
    state.cells.set(row.symbol, cells);
    tbody.appendChild(tr);
    updateRow(row, false);
  }
  markSelected();
}

function setText(td, text, flash) {
  if (td.textContent === text) return;
  td.textContent = text;
  if (flash) { td.classList.remove("flash"); void td.offsetWidth; td.classList.add("flash"); }
}

function updateRow(row, flash = true) {
  const c = state.cells.get(row.symbol);
  if (!c) return;
  const m = row.metrics;
  setText(c.price, num(row.price), flash);
  setText(c.change, signedPct(row.change_pct), false);
  setText(c.vol10, pct(m.vol["10"]), false);
  setText(c.vol30, pct(m.vol["30"]), false);
  setText(c.mdd, pct(m.max_drawdown), false);
  setText(c.idd, pct(m.intraday_drawdown, 2), false);
  setText(c.beta, row.is_index ? "-" : num(m.beta), false);
  setText(c.atr, pct(m.atr_pct, 2), false);
}

function markSelected() {
  for (const [sym, c] of state.cells) c.tr.classList.toggle("selected", sym === state.selected);
}

// ---------- metrics panel ----------

function buildMetrics() {
  const root = document.getElementById("metrics");
  root.replaceChildren();
  state.metricEls.clear();
  const row = selectedRow();
  if (!row) return;
  for (const m of METRICS) {
    const box = document.createElement("div");
    box.className = "metric";
    const top = document.createElement("div");
    top.className = "metric-row";
    const label = document.createElement("span");
    label.className = "metric-label";
    label.textContent = m.label();
    const value = document.createElement("span");
    value.className = "metric-value";
    top.append(label, value);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "how-btn";
    const how = document.createElement("div");
    how.className = "how";
    how.hidden = !state.open.has(m.id);
    btn.textContent = state.open.has(m.id) ? t("how.close") : t("how.open");
    btn.setAttribute("aria-expanded", String(state.open.has(m.id)));
    btn.addEventListener("click", () => {
      const open = how.hidden;
      how.hidden = !open;
      open ? state.open.add(m.id) : state.open.delete(m.id);
      btn.textContent = open ? t("how.close") : t("how.open");
      btn.setAttribute("aria-expanded", String(open));
      if (open) refreshExplain();
      renderHow(m);
    });
    box.append(top, btn, how);
    root.appendChild(box);
    state.metricEls.set(m.id, { value, how });
  }
  updateMetrics();
  state.open.forEach((id) => renderHow(METRICS.find((m) => m.id === id)));
}

function updateMetrics() {
  const row = selectedRow();
  if (!row) return;
  for (const m of METRICS) {
    const el = state.metricEls.get(m.id);
    if (!el) continue;
    const isBenchmarkBeta = row.is_index && m.id === "beta";
    const text = isBenchmarkBeta ? "-" : FORMATS[m.fmt](m.get(row.metrics));
    if (el.value.textContent !== text) el.value.textContent = text;
  }
}

function renderHow(m) {
  const el = state.metricEls.get(m.id);
  if (!el || el.how.hidden) return;
  const row = selectedRow();
  const e = state.explain?.symbol === state.selected ? state.explain.metrics[m.id] : null;
  const box = el.how;
  box.replaceChildren();
  const add = (tag, text, cls) => { const n = document.createElement(tag); n.textContent = text; if (cls) n.className = cls; box.appendChild(n); return n; };
  add("h4", t("how.formula"));
  add("div", m.formula());
  if (row?.is_index && m.id === "beta") { add("div", t("how.benchmark"), "muted"); return; }
  if (!e) { add("div", "...", "muted"); return; }
  if (e.value === null) {
    add("div", t("how.not_enough", { available: e.inputs.available, needed: e.inputs.needed }), "muted");
    return;
  }
  add("h4", t("how.inputs"));
  const table = document.createElement("table");
  for (const [key, value] of Object.entries(e.inputs)) {
    const tr = table.insertRow();
    tr.insertCell().textContent = t(`input.${key}`);
    tr.insertCell().textContent = fmtInput(key, value);
  }
  box.appendChild(table);
  add("h4", t("how.result"));
  add("div", FORMATS[m.fmt](e.value), "result");
}

async function refreshExplain() {
  if (!state.selected || state.open.size === 0) return;
  const sym = state.selected;
  try {
    const r = await fetch(`/api/symbols/${sym}/explain`);
    if (!r.ok || sym !== state.selected) return;
    state.explain = await r.json();
    state.open.forEach((id) => renderHow(METRICS.find((m) => m.id === id)));
  } catch { /* the next poll will try again */ }
}

// ---------- chart ----------

let chart = null;
let series = null;

function initChart() {
  chart = LightweightCharts.createChart(document.getElementById("chart"), {
    autoSize: true,
    layout: {
      background: { type: "solid", color: "#131b26" },
      textColor: "#8a99ad",
      attributionLogo: true, // licence requirement: keep the TradingView attribution
    },
    grid: { vertLines: { color: "#1a2433" }, horzLines: { color: "#1a2433" } },
    rightPriceScale: { borderColor: "#243044" },
    timeScale: { borderColor: "#243044", timeVisible: true, secondsVisible: false },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  // Conventional candle colours, muted. They describe direction only.
  series = chart.addSeries(LightweightCharts.CandlestickSeries, {
    upColor: "#4cc2a0", downColor: "#d9686d", borderVisible: false,
    wickUpColor: "#4cc2a0", wickDownColor: "#d9686d",
  });
}

async function loadHistory() {
  const sym = state.selected, view = state.view;
  state.loadedKey = null;
  series.setData([]);
  let h;
  try {
    const r = await fetch(`/api/symbols/${sym}/history`);
    if (!r.ok) return;
    h = await r.json();
  } catch { return; }
  if (sym !== state.selected || view !== state.view) return; // the user already clicked elsewhere
  state.session = h.session;
  const data = view === "1m" ? h.minute : h.daily;
  chart.applyOptions({ timeScale: { timeVisible: view === "1m" } });
  series.setData(data);
  if (view === "1d" && data.length > 130) {
    chart.timeScale().setVisibleLogicalRange({ from: data.length - 130, to: data.length + 3 });
  } else {
    chart.timeScale().fitContent();
  }
  state.loadedKey = `${sym}|${view}`;
}

function applyLive(u) {
  if (state.loadedKey !== `${u.symbol}|${state.view}`) return;
  try {
    if (state.view === "1m") {
      u.finished.forEach((b) => series.update(b));
      if (u.candle) series.update(u.candle);
    } else if (u.day) {
      series.update(u.day);
    }
  } catch { /* an update older than the newest bar; a history reload repairs it */ }
}

// ---------- selection, language ----------

function select(symbol) {
  if (!state.rows.has(symbol)) return;
  state.selected = symbol;
  state.explain = null;
  markSelected();
  applyI18n();
  buildMetrics();
  loadHistory();
  refreshExplain();
}

function setLang(lang) {
  state.lang = lang;
  localStorage.setItem("rulemark.lang", lang);
  applyI18n();
  buildTable();
  buildMetrics();
}

// ---------- footer and connection status ----------

function renderSourceLabel() {
  const s = state.status;
  const el = document.getElementById("f-source");
  if (!s) { el.textContent = "-"; return; }
  const key = `source.${s.source}`;
  el.textContent = hasText(key) ? t(key, { speed: s.speed ?? "" }) : t("source.unknown");
  document.getElementById("f-session").textContent = s.session ?? "-";
}

function tickStatus() {
  const age = (performance.now() - state.lastMsg) / 1000;
  const fresh = state.lastMsg > 0;
  document.getElementById("f-fresh").textContent = !fresh ? t("fresh.waiting")
    : age > FRESH_LIMIT_S ? t("fresh.stale", { s: age.toFixed(0) }) : t("fresh.ago", { s: age.toFixed(1) });
  const conn = document.getElementById("conn");
  const live = state.wsOpen && fresh && age <= FRESH_LIMIT_S;
  conn.className = `conn ${live ? "live" : state.wsOpen ? "" : "lost"}`;
  document.getElementById("conn-text").textContent = live ? t("conn.live") : state.wsOpen ? t("conn.connecting") : t("conn.lost");
}

// ---------- rendering loop and websocket ----------

let renderQueued = false;
function queueRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    for (const sym of state.dirty) updateRow(state.rows.get(sym));
    if (state.dirty.has(state.selected)) updateMetrics();
    state.dirty.clear();
  });
}

function onMessage(msg) {
  state.lastMsg = performance.now();
  if (msg.type === "snapshot") {
    state.status = msg;
    renderSourceLabel();
    for (const row of msg.symbols) state.rows.set(row.symbol, row);
    if (state.cells.size === 0) buildTable();
    else msg.symbols.forEach((r) => updateRow(r, false));
    // After a RE-connect the chart may have missed bars; the first snapshot needs no reload.
    if (state.selected && state.seenSnapshot) loadHistory();
    state.seenSnapshot = true;
  } else if (msg.type === "update") {
    for (const u of msg.updates) {
      state.rows.set(u.symbol, u);
      state.dirty.add(u.symbol);
      if (u.symbol === state.selected && u.session !== state.session) {
        state.session = u.session; // a new simulated day began: reload today's candles
        loadHistory();
        state.status = { ...state.status, session: u.session };
        renderSourceLabel();
      }
      applyLive(u);
    }
    queueRender();
  }
}

let retry = 1000;
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { state.wsOpen = true; retry = 1000; };
  ws.onmessage = (e) => onMessage(JSON.parse(e.data));
  ws.onclose = () => {
    state.wsOpen = false;
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 8000);
  };
  ws.onerror = () => ws.close();
}

// ---------- start ----------

async function main() {
  state.dict = await (await fetch("/i18n.json")).json();
  document.getElementById("lang-toggle").addEventListener("click", () => setLang(state.lang === "en" ? "he" : "en"));
  document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => {
    state.view = b.dataset.view;
    applyI18n();
    loadHistory();
  }));
  applyI18n();
  initChart();

  const first = await (await fetch("/api/symbols")).json();
  state.status = first;
  for (const row of first.symbols) state.rows.set(row.symbol, row);
  buildTable();
  select(first.symbols.find((r) => !r.is_index)?.symbol ?? first.symbols[0].symbol);
  state.session = first.session;
  connect();
  setInterval(tickStatus, 250);
  setInterval(refreshExplain, 1000);
  tickStatus();
}

main().catch((err) => {
  console.error(err);
  document.getElementById("conn-text").textContent = String(err);
});
