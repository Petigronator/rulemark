"use strict";
/* The metrics panel of the selected symbol. Every number can show how it was calculated. */

const FORMATS = {
  pct1: (v) => pct(v, 1), pct2: (v) => pct(v, 2), pct3: (v) => pct(v, 3),
  num2: (v) => num(v, 2), num4: (v) => num(v, 4), int: (v) => String(v),
  exp: (v) => v.toExponential(3), text: (v) => String(v),
};

const METRICS = [
  ...[10, 20, 30, 60].map((n) => ({
    id: `vol_${n}`, label: () => t("metric.vol", { n }), formula: () => t("formula.vol", { n }),
    value: (metrics) => metrics.vol[String(n)], format: "pct1",
  })),
  metric("max_drawdown", "pct1"),
  metric("intraday_drawdown", "pct2"),
  metric("intraday_max_drawdown", "pct2"),
  { ...metric("beta", "num2"), label: () => t("metric.beta", { index: state.status?.index ?? "" }) },
  metric("atr_pct", "pct2"),
];

function metric(id, format) {
  return {
    id, format,
    label: () => t(`metric.${id}`),
    formula: () => t(`formula.${id}`),
    value: (metrics) => metrics[id],
  };
}

// The inputs of a calculation, as they come from the server, and how each is shown.
const INPUT_FORMAT = {
  returns_used: "int", first_close: "num2", last_close: "num2", stdev_daily: "pct3",
  annualisation: "num4", window_days: "int", peak_price: "num2", peak_date: "text",
  trough_price: "num2", trough_date: "text", price: "num2", high_today: "num2",
  ticks_today: "int", covariance: "exp", market_variance: "exp", period: "int",
  atr: "num4", today_true_range: "num4", available: "int", needed: "int",
};

const metricsPanel = {
  elements: new Map(), // metric id -> { value, button, how }
  open: new Set(), // ids of the metrics that show their calculation
  explained: null, // the numbers behind every metric of one symbol, from the server
};

// ---------- the list of numbers ----------

function buildMetrics() {
  metricsPanel.elements.clear();
  byId("metrics").replaceChildren(...(selectedRow() ? METRICS.map(metricBox) : []));
  updateMetrics();
  renderOpenCalculations();
}

function metricBox(metric) {
  const value = el("span", null, "metric-value");
  const line = el("div", null, "metric-row");
  line.append(el("span", metric.label(), "metric-label"), value);
  const button = el("button", null, "how-btn");
  button.type = "button";
  button.addEventListener("click", () => toggleCalculation(metric));
  const how = el("div", null, "how");
  metricsPanel.elements.set(metric.id, { value, button, how });
  showOpenOrClosed(metric);

  const box = el("div", null, "metric");
  box.append(line, button, how);
  return box;
}

function updateMetrics() {
  const row = selectedRow();
  if (!row) return;
  for (const metric of METRICS) {
    const element = metricsPanel.elements.get(metric.id)?.value;
    if (!element) continue;
    const text = isBetaOfTheIndex(metric) ? "-" : FORMATS[metric.format](metric.value(row.metrics));
    if (element.textContent !== text) element.textContent = text;
  }
}

const isBetaOfTheIndex = (metric) => metric.id === "beta" && selectedRow()?.is_index;

function renderMetricsTitle() {
  byId("metrics-title").textContent = t("metrics.title", { symbol: state.selected ?? "" });
}

// ---------- "How is this calculated?" ----------

function toggleCalculation(metric) {
  if (!metricsPanel.open.delete(metric.id)) metricsPanel.open.add(metric.id);
  showOpenOrClosed(metric);
  renderCalculation(metric);
  refreshCalculations();
}

function showOpenOrClosed(metric) {
  const { button, how } = metricsPanel.elements.get(metric.id);
  const isOpen = metricsPanel.open.has(metric.id);
  how.hidden = !isOpen;
  button.textContent = t(isOpen ? "how.close" : "how.open");
  button.setAttribute("aria-expanded", String(isOpen));
}

/* Called every second, so the inputs stay as live as the numbers. */
async function refreshCalculations() {
  if (!state.selected || metricsPanel.open.size === 0) return;
  const symbol = state.selected;
  try {
    const answer = await fetch(`/api/symbols/${symbol}/explain`);
    if (!answer.ok || symbol !== state.selected) return;
    metricsPanel.explained = await answer.json();
    renderOpenCalculations();
  } catch { /* the next refresh tries again */ }
}

function renderOpenCalculations() {
  METRICS.filter((metric) => metricsPanel.open.has(metric.id)).forEach(renderCalculation);
}

function renderCalculation(metric) {
  const how = metricsPanel.elements.get(metric.id)?.how;
  if (!how || how.hidden) return;
  how.replaceChildren(el("h4", t("how.formula")), el("div", metric.formula()), ...inputsAndResult(metric));
}

function inputsAndResult(metric) {
  if (isBetaOfTheIndex(metric)) return [el("div", t("how.benchmark"), "muted")];
  const { explained } = metricsPanel;
  if (explained?.symbol !== state.selected) return [el("div", "...", "muted")]; // on its way
  const { inputs, value } = explained.metrics[metric.id];
  if (value === null) {
    return [el("div", t("how.not_enough", { available: inputs.available, needed: inputs.needed }), "muted")];
  }
  return [
    el("h4", t("how.inputs")), inputsTable(inputs),
    el("h4", t("how.result")), el("div", FORMATS[metric.format](value), "result"),
  ];
}

function inputsTable(inputs) {
  const table = el("table");
  for (const [name, value] of Object.entries(inputs)) {
    const row = table.insertRow();
    row.insertCell().textContent = t(`input.${name}`);
    row.insertCell().textContent = orNotAvailable(value, FORMATS[INPUT_FORMAT[name] ?? "text"]);
  }
  return table;
}
