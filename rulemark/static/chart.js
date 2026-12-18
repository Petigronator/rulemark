"use strict";
/* The candle chart of the selected symbol: today by the minute, or day by day. */

const DAILY_CANDLES_SHOWN = 130; // about half a year; the user can scroll back further

const chart = {
  api: null, // the lightweight-charts chart
  candles: null, // its candle series
  view: "1m", // "1m" (today, by the minute) or "1d" (daily)
  session: null, // the trading day of the minute candles
  loaded: null, // "SYMBOL|view" the chart shows now; null while loading
};

function initChart() {
  chart.api = LightweightCharts.createChart(byId("chart"), {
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
  chart.candles = chart.api.addSeries(LightweightCharts.CandlestickSeries, {
    upColor: "#4cc2a0", downColor: "#d9686d", borderVisible: false,
    wickUpColor: "#4cc2a0", wickDownColor: "#d9686d",
  });
  for (const button of viewButtons()) button.addEventListener("click", () => chooseView(button.dataset.view));
}

const viewButtons = () => document.querySelectorAll("[data-view]");

function chooseView(view) {
  chart.view = view;
  renderChartHead();
  loadHistory();
}

function renderChartHead() {
  const row = selectedRow();
  byId("chart-title").textContent = row ? t("chart.title", { symbol: row.symbol, name: row.name }) : t("chart.loading");
  for (const button of viewButtons()) button.classList.toggle("active", button.dataset.view === chart.view);
}

async function loadHistory() {
  const { view } = chart;
  const symbol = state.selected;
  chart.loaded = null;
  chart.candles.setData([]);
  const history = await fetchHistory(symbol);
  if (!history) return;
  if (symbol !== state.selected || view !== chart.view) return; // the user already clicked elsewhere
  chart.session = history.session;
  showCandles(view, view === "1m" ? history.minute : history.daily);
  chart.loaded = `${symbol}|${view}`;
}

async function fetchHistory(symbol) {
  try {
    const answer = await fetch(`/api/symbols/${symbol}/history`);
    return answer.ok ? await answer.json() : null;
  } catch {
    return null;
  }
}

function showCandles(view, candles) {
  chart.api.applyOptions({ timeScale: { timeVisible: view === "1m" } });
  chart.candles.setData(candles);
  if (view === "1d" && candles.length > DAILY_CANDLES_SHOWN) {
    const range = { from: candles.length - DAILY_CANDLES_SHOWN, to: candles.length + 3 };
    chart.api.timeScale().setVisibleLogicalRange(range);
  } else {
    chart.api.timeScale().fitContent();
  }
}

/* A live update of one symbol: moves the newest candle, or adds the next one. */
function updateChart(update) {
  if (chart.loaded !== `${update.symbol}|${chart.view}`) return;
  const candles = chart.view === "1m" ? [...update.finished, update.candle] : [update.day];
  try {
    candles.filter(Boolean).forEach((candle) => chart.candles.update(candle));
  } catch { /* older than the newest candle; the next history load repairs it */ }
}
