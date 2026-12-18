"use strict";
/* Starts the screen and holds what concerns all of it: the selected symbol and the language.
   Plain JavaScript, no build step. Data flow: REST once for the first picture, then the live
   connection. All visible text comes from i18n.json (English and Hebrew).

     state.js       what every part needs to know     chart.js       the candle chart
     helpers.js     texts, page elements, numbers     card.js        the ticker ID card
     watchlist.js   the table of symbols              rules.js       levels and messages
     metrics.js     the numbers and their formulas    voice.js       reads messages aloud
     connection.js  live updates and status                                                  */

function select(symbol) {
  if (!state.rows.has(symbol)) return;
  state.selected = symbol;
  markSelectedRow();
  renderChartHead();
  renderMetricsTitle();
  renderForm(); // the level form names the selected symbol
  buildMetrics();
  loadHistory();
  refreshCalculations();
}

function setLanguage(lang) {
  state.lang = lang;
  localStorage.setItem("rulemark.lang", lang);
  renderFixedTexts();
  renderSource();
  buildWatchlist();
  buildMetrics();
  renderCard();
  rulesLanguageChanged();
}

/* Headings, labels and buttons: everything that changes with the language only. */
function renderFixedTexts() {
  document.documentElement.lang = state.lang;
  document.documentElement.dir = state.lang === "he" ? "rtl" : "ltr";
  for (const element of document.querySelectorAll("[data-i18n]")) element.textContent = t(element.dataset.i18n);
  byId("lookup-input").placeholder = t("lookup.placeholder");
  byId("lang-toggle").textContent = t("lang.switch_to");
  renderBetaHeading();
  renderChartHead();
  renderMetricsTitle();
}

async function main() {
  state.texts = await (await fetch("/i18n.json")).json();
  byId("lang-toggle").addEventListener("click", () => setLanguage(state.lang === "en" ? "he" : "en"));
  initCard();
  initRules();
  initChart();
  renderFixedTexts();

  state.status = await (await fetch("/api/symbols")).json();
  for (const row of state.status.symbols) state.rows.set(row.symbol, row);
  chart.session = state.status.session;
  renderSource();
  renderBetaHeading(); // names the benchmark index, known only now
  buildWatchlist();
  const firstStock = state.status.symbols.find((row) => !row.is_index) ?? state.status.symbols[0];
  select(firstStock.symbol);

  connect();
  renderFreshness();
  setInterval(renderFreshness, 250);
  setInterval(refreshCalculations, 1000);
}

main().catch((error) => {
  console.error(error);
  byId("conn-text").textContent = String(error);
});
