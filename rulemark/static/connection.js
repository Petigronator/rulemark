"use strict";
/* The live connection: one websocket that pushes updates (at most about 20 per second for
   each symbol, chosen by the server), and the status shown in the header and footer. */

const FRESH_LIMIT_S = 5; // after this long without any message the data is called stale
const FIRST_RETRY_MS = 1000;
const LONGEST_RETRY_MS = 8000;

const connection = {
  isOpen: false,
  lastMessageAt: null, // performance.now() of the newest message
  retryMs: FIRST_RETRY_MS,
  hadSnapshot: false, // to tell a re-connect from the first connect
  changed: new Set(), // symbols that changed since the last drawing
};

function connect() {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket.onopen = () => {
    connection.isOpen = true;
    connection.retryMs = FIRST_RETRY_MS;
  };
  socket.onmessage = (event) => onMessage(JSON.parse(event.data));
  socket.onclose = () => {
    connection.isOpen = false;
    setTimeout(connect, connection.retryMs);
    connection.retryMs = Math.min(connection.retryMs * 2, LONGEST_RETRY_MS);
  };
  socket.onerror = () => socket.close();
}

// ---------- messages ----------

function onMessage(message) {
  connection.lastMessageAt = performance.now();
  if (message.type === "snapshot") onSnapshot(message);
  else if (message.type === "update") message.updates.forEach(onUpdate);
  else if (message.type === "rule_reached") ruleReached(message.rule);
}

/* The full picture, sent once after every connect. */
function onSnapshot(snapshot) {
  state.status = snapshot;
  renderSource();
  for (const row of snapshot.symbols) {
    state.rows.set(row.symbol, row);
    updateWatchlistRow(row, { flash: false });
  }
  if (connection.hadSnapshot) loadHistory(); // the chart may have missed candles while disconnected
  connection.hadSnapshot = true;
  loadRules(); // also catches a level that was reached while disconnected
}

function onUpdate(update) {
  state.rows.set(update.symbol, update);
  if (update.symbol === state.selected && update.session !== chart.session) startNewDay(update.session);
  updateChart(update);
  drawSoon(update.symbol);
}

function startNewDay(session) {
  chart.session = session;
  state.status = { ...state.status, session };
  renderSource();
  loadHistory();
}

/* Draws at most once per screen frame, however many updates came in. */
function drawSoon(symbol) {
  if (connection.changed.size === 0) requestAnimationFrame(drawChanged);
  connection.changed.add(symbol);
}

function drawChanged() {
  for (const symbol of connection.changed) updateWatchlistRow(state.rows.get(symbol));
  if (connection.changed.has(state.selected)) updateMetrics();
  connection.changed.clear();
}

// ---------- status ----------

function renderSource() {
  const { status } = state;
  byId("f-source").textContent = status ? sourceName(status) : "-";
  byId("f-session").textContent = status?.session ?? "-";
}

function sourceName(status) {
  const key = `source.${status.source}`;
  return hasText(key) ? t(key, { speed: status.speed ?? "" }) : t("source.unknown");
}

/* Called a few times per second: the age of the data grows also when nothing arrives. */
function renderFreshness() {
  const { isOpen, lastMessageAt } = connection;
  const age = lastMessageAt === null ? null : (performance.now() - lastMessageAt) / 1000;
  const isStale = age !== null && age > FRESH_LIMIT_S;
  if (age === null) byId("f-fresh").textContent = t("fresh.waiting");
  else byId("f-fresh").textContent = isStale ? t("fresh.stale", { s: age.toFixed(0) }) : t("fresh.ago", { s: age.toFixed(1) });

  const isLive = isOpen && age !== null && !isStale;
  byId("conn").className = `conn ${isLive ? "live" : isOpen ? "" : "lost"}`;
  byId("conn-text").textContent = t(isLive ? "conn.live" : isOpen ? "conn.connecting" : "conn.lost");
}
