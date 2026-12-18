"use strict";
/* The watchlist table: one row per symbol, updated live. */

const watchlistRows = new Map(); // symbol -> its <tr> and value cells

const WATCHLIST_COLUMNS = {
  price: (row) => num(row.price),
  change: (row) => signedPct(row.change_pct),
  vol10: (row) => pct(row.metrics.vol["10"]),
  vol30: (row) => pct(row.metrics.vol["30"]),
  maxDrawdown: (row) => pct(row.metrics.max_drawdown),
  intradayDrawdown: (row) => pct(row.metrics.intraday_drawdown, 2),
  beta: (row) => (row.is_index ? "-" : num(row.metrics.beta)), // the index has no beta against itself
  atr: (row) => pct(row.metrics.atr_pct, 2),
};

function buildWatchlist() {
  watchlistRows.clear();
  const tableRows = [];
  for (const row of state.rows.values()) {
    tableRows.push(watchlistRow(row));
    updateWatchlistRow(row, { flash: false });
  }
  document.querySelector("#watch tbody").replaceChildren(...tableRows);
  markSelectedRow();
}

function watchlistRow(row) {
  const tr = el("tr", null, "row");
  tr.tabIndex = 0;
  tr.dataset.symbol = row.symbol;
  const name = el("td");
  name.append(el("span", row.symbol, "sym"), el("span", row.name, "sym-name"));
  if (row.is_index) name.append(el("span", t("watch.benchmark"), "tag"));
  tr.append(name);

  const cells = {};
  for (const column of Object.keys(WATCHLIST_COLUMNS)) {
    cells[column] = el("td", null, "num");
    tr.append(cells[column]);
  }
  watchlistRows.set(row.symbol, { tr, cells });

  tr.addEventListener("click", () => userSelect(row.symbol));
  tr.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault(); // the space bar would scroll the page
    if (!event.repeat) userSelect(row.symbol); // holding the key down is one action
  });
  return tr;
}

function updateWatchlistRow(row, { flash = true } = {}) {
  const cells = watchlistRows.get(row.symbol)?.cells;
  if (!cells) return;
  for (const [column, format] of Object.entries(WATCHLIST_COLUMNS)) {
    const text = format(row);
    if (cells[column].textContent === text) continue;
    cells[column].textContent = text;
    if (flash && column === "price") flashCell(cells[column]);
  }
}

function flashCell(cell) {
  cell.classList.remove("flash");
  void cell.offsetWidth; // makes the browser notice the removal, so the animation starts again
  cell.classList.add("flash");
}

function markSelectedRow() {
  for (const [symbol, { tr }] of watchlistRows) tr.classList.toggle("selected", symbol === state.selected);
}

function renderBetaHeading() {
  const heading = byId("col-beta");
  heading.textContent = t("col.beta");
  heading.title = t("metric.beta", { index: state.status?.index ?? "" });
}
