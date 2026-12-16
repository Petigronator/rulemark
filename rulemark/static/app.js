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
  card: null, // ticker ID card: {loading} | {error} | {data}; null = panel closed
  cardSeq: 0, // the newest lookup wins if several are in flight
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
  document.getElementById("lookup-input").placeholder = t("lookup.placeholder");
  document.getElementById("lang-toggle").textContent = t("lang.switch_to");
  const index = state.status?.index ?? "";
  const beta = document.getElementById("col-beta");
  beta.textContent = t("col.beta");
  beta.title = t("metric.beta", { index });
  document.getElementById("chart-title").textContent = selectedRow()
    ? t("chart.title", { symbol: state.selected, name: selectedRow().name }) : t("chart.loading");
  document.getElementById("metrics-title").textContent = t("metrics.title", { symbol: state.selected ?? "" });
  document.querySelectorAll(".seg-btn[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));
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

// ---------- ticker ID card (W7) ----------
// Everything on the card is facts from the reference lists, shown the same way for every
// ticker: no highlight, no default, no "did you mean". Names come from outside, so they go
// in with textContent only, never as HTML.

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
const ltr = (text) => { const b = document.createElement("bdi"); b.dir = "ltr"; b.textContent = text; return b; };

async function openCard(raw) {
  const symbol = raw.trim().replaceAll("/", "."); // BRK/B: a slash would break the address
  if (!symbol) return;
  const seq = ++state.cardSeq;
  state.card = { loading: symbol };
  renderCard();
  let next;
  try {
    const r = await fetch(`/api/ticker/${encodeURIComponent(symbol)}/card`);
    if (r.ok) next = { data: await r.json() };
    else next = { error: r.status === 422 ? "invalid" : r.status === 503 ? "unavailable" : "generic" };
  } catch { next = { error: "generic" }; }
  if (seq !== state.cardSeq) return; // the user looked up something else meanwhile
  state.card = next;
  renderCard();
}

function closeCard() {
  state.cardSeq++;
  state.card = null;
  renderCard();
}

function fact(list, label, ...content) {
  list.appendChild(el("dt", label));
  const dd = el("dd");
  dd.append(...content);
  list.appendChild(dd);
}

// "-3x" must stay one left-to-right unit inside a Hebrew sentence (an isolate keeps the sign in front).
const multipleText = (m) => `\u2066${m}x\u2069`;

function leverageContent(lev, checked) {
  if (!checked) return [el("span", t("card.lev.not_checked"))];
  if (!lev) return [el("span", t("card.lev.none"))];
  if (lev.unclear) return [el("span", t("card.lev.unclear", { matched: lev.matched }))];
  const kind = lev.leveraged && lev.inverse ? "both" : lev.inverse ? "inverse" : "leveraged";
  const out = [el("span", t(`card.lev.${kind}`)), el("span", t("card.lev.reason", { matched: lev.matched }), "why")];
  if (lev.multiple == null) out.push(el("span", t("card.lev.no_multiple"), "why"));
  else if (lev.issuer) out.push(el("span", t("card.lev.multiple", { issuer: lev.issuer, multiple: multipleText(lev.multiple) }), "why"));
  else out.push(el("span", t("card.lev.multiple_generic", { multiple: multipleText(lev.multiple) }), "why"));
  return out;
}

function nameWithSymbol(row) {
  const wrap = el("span");
  wrap.append(ltr(row.symbol), document.createTextNode(" "), ltr(row.name));
  return wrap;
}

function renderCard() {
  const panel = document.getElementById("card-panel");
  const body = document.getElementById("card-body");
  body.replaceChildren();
  panel.hidden = state.card == null;
  if (state.card == null) return;
  if (state.card.loading) { body.appendChild(el("p", t("card.loading"), "muted")); return; }
  if (state.card.error) { body.appendChild(el("p", t(`card.error.${state.card.error}`), "muted")); return; }
  const c = state.card.data;

  const head = el("div", null, "card-head");
  head.appendChild(el("span", c.symbol, "card-symbol"));
  if (c.name) head.appendChild(el("span", c.name, "card-name")).dir = "auto";
  body.appendChild(head);
  for (const n of c.notes) body.appendChild(el("p", t(`card.note.${n}`), "card-note"));

  if (!c.found) {
    body.appendChild(el("p", t("card.not_found", { symbol: c.symbol })));
  } else {
    const facts = el("dl", null, "facts");
    const name = el("span", c.name); name.dir = "auto";
    fact(facts, t("card.field.name"), name);
    fact(facts, t("card.field.exchange"), el("span", c.exchange ?? t("card.exchange.none")));
    const a = c.asset_type;
    fact(facts, t("card.field.type"), el("span", t(`card.type.${a.type}`)),
      el("span", t(`card.basis.${a.basis}`, { word: a.matched ?? "" }), "why"));
    fact(facts, t("card.field.leverage"), ...leverageContent(c.leverage, c.leverage_checked));
    fact(facts, t("card.field.class"), el("span", c.share_class ?? t("card.class.none")));
    if (c.same_company.length === 0) {
      fact(facts, t("card.field.same_company"), el("span", t("card.same.none")));
    } else {
      const ul = el("ul");
      for (const s of c.same_company) {
        const li = el("li");
        li.append(nameWithSymbol(s), el("span", `${t(`card.type.short.${s.asset_type}`)}, ${t(`card.same.${s.basis}`)}`, "why"));
        ul.appendChild(li);
      }
      fact(facts, t("card.field.same_company"), ul);
    }
    body.appendChild(facts);
    if (c.test_issue) body.appendChild(el("p", t("card.test_issue"), "card-note"));
  }

  body.appendChild(el("h3", t("card.similar.title")));
  body.appendChild(el("p", t("card.similar.note"), "card-note"));
  if (c.similar.length === 0) {
    body.appendChild(el("p", t("card.similar.none"), "muted"));
  } else {
    const wrap = el("div", null, "table-wrap similar-wrap");
    const table = el("table", null, "similar");
    const headRow = table.createTHead().insertRow();
    for (const key of ["col.symbol", "card.col.name", "card.col.exchange", "card.col.type", "card.col.rules"]) {
      headRow.appendChild(el("th", t(key)));
    }
    const tbody = table.createTBody();
    for (const s of c.similar) { // already alphabetical from the server; same shape for every row
      const tr = tbody.insertRow();
      const symCell = tr.insertCell();
      symCell.className = "sym-cell";
      const open = el("button", s.symbol, "link-btn");
      open.type = "button";
      open.addEventListener("click", () => { document.getElementById("lookup-input").value = s.symbol; openCard(s.symbol); });
      symCell.appendChild(open);
      const nameCell = tr.insertCell();
      nameCell.dir = "auto";
      nameCell.textContent = s.name;
      tr.insertCell().textContent = s.exchange ?? t("card.exchange.none");
      tr.insertCell().textContent = t(`card.type.short.${s.asset_type}`);
      const rules = tr.insertCell();
      for (const r of s.rules) rules.appendChild(el("div", t(`card.rule.${r.id}`, r.params)));
    }
    wrap.appendChild(table);
    body.appendChild(wrap);
  }

  const src = el("p", null, "card-source");
  const parts = c.sources.map((s) => `${t(`card.source.${s.id}`)}${s.as_of ? `, ${t("card.asof", { date: s.as_of })}` : ""}`);
  src.textContent = `${t("card.source")}: ${parts.join("; ")}`;
  body.appendChild(src);
  body.appendChild(el("p", t("card.disclaimer"), "card-source"));
}

// ---------- selection, language ----------

function select(symbol) {
  if (!state.rows.has(symbol)) return;
  state.selected = symbol;
  state.explain = null;
  markSelected();
  applyI18n();
  renderForm(); // the level field names the selected symbol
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
  renderCard();
  document.getElementById("rule-example-text").hidden = true; // it was in the other language
  renderRules();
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
    loadRules(); // also catches a level that was reached while the page was disconnected
  } else if (msg.type === "rule_reached") {
    ruleReached(msg.rule);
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
  document.querySelectorAll(".seg-btn[data-view]").forEach((b) => b.addEventListener("click", () => {
    state.view = b.dataset.view;
    applyI18n();
    loadHistory();
  }));
  document.getElementById("lookup").addEventListener("submit", (e) => {
    e.preventDefault();
    openCard(document.getElementById("lookup-input").value);
  });
  document.getElementById("card-close").addEventListener("click", closeCard);
  initRules();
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
