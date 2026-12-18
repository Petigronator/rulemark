"use strict";
/* The viewing log (concept I2): how many times you switched to a ticker or came back to it.
   This file holds what the user does and the requests to the server; log_view.js draws.
   Product rules (legal check): nothing is recorded before a yes, the log shows counts and times
   only, and it never triggers anything else. All counting rules are in viewing_log.py. */

const OWN_RULE_MAX = 500;
const LOG_REFRESH_MS = 60_000;

const log = {
  data: null, // the newest summary from the server
  isShown: false, // the log covers the watchlist and the chart
  askLater: false, // the first question was closed without an answer
  lastRequest: Promise.resolve(), // requests run one after the other, see inOrder()
  errorKey: null, // text key of the last problem
  openTimes: new Set(), // symbols whose "Show times" is open
  draft: null, // the rule being written: { symbol, text }
  isChoosingTicker: false, // "Write a rule for another ticker" was pressed
  isDeletingLog: false, // the question before deleting the log is on the screen
  ruleToDelete: null, // the symbol whose rule the user is asked about
};

// ---------- server ----------

/* One after the other, so a late check can never land after a deletion. */
function inOrder(method, path, body) {
  log.lastRequest = log.lastRequest.then(() => logRequest(method, path, body));
  return log.lastRequest;
}

async function logRequest(method, path, body) {
  try {
    const answer = await fetch(path, {
      method,
      headers: { "content-type": "application/json" },
      body: body && JSON.stringify(body),
    });
    if (!answer.ok) return { ok: false, code: (await answer.json()).detail };
    return { ok: true, data: answer.status === 204 ? null : await answer.json() };
  } catch {
    return { ok: false };
  }
}

async function loadLog(focusKey) {
  const answer = await inOrder("GET", "/api/log");
  if (answer.ok) log.data = answer.data;
  renderLog(focusKey);
}

/* Sends a change, then shows what is really saved. After a problem the typed text stays. */
async function changeLog(method, path, body, focusKey) {
  const answer = await inOrder(method, path, body);
  if (answer.ok) closeQuestions();
  else log.errorKey = hasText(`log.error.${answer.code}`) ? `log.error.${answer.code}` : "log.error.failed";
  await loadLog(answer.ok ? focusKey : undefined);
}

// ---------- what is counted ----------

function recordCheck(kind) {
  if (log.data?.answer) inOrder("POST", "/api/log/check", { symbol: state.selected, kind });
}

function onWindowReturn() {
  if (!log.isShown) recordCheck("return"); // the log covers the ticker
}

// ---------- what the user does ----------

function showLog(isShown) {
  log.isShown = isShown;
  closeQuestions();
  renderLog("log-toggle");
  if (!isShown) return;
  window.scrollTo(0, 0);
  byId("log-title").focus();
  loadLog();
}

function askNextTime() {
  log.askLater = true;
  showLog(false);
}

const setRecording = (on) => changeLog("PUT", "/api/log/recording", { on }, log.isShown ? "recording" : "log-toggle");
const deleteLog = () => changeLog("DELETE", "/api/log", undefined, "delete-log");
const deleteOwnRule = (symbol) => changeLog("DELETE", `/api/log/rules/${symbol}`, undefined, `rule-${symbol}`);

function saveDraft() {
  const { symbol, text } = log.draft;
  changeLog("PUT", `/api/log/rules/${symbol}`, { text }, `rule-${symbol}`);
}

/* Only one question or text field at a time. */
function closeQuestions() {
  log.errorKey = null;
  log.draft = null;
  log.isChoosingTicker = false;
  log.isDeletingLog = false;
  log.ruleToDelete = null;
}

function ask(question, focusKey) {
  closeQuestions();
  Object.assign(log, question);
  renderLog(focusKey);
}

const writeRule = (symbol, text = "") => ask({ draft: { symbol, text } }, "draft");
const chooseTicker = () => ask({ isChoosingTicker: true }, "choice");
const askToDeleteLog = () => ask({ isDeletingLog: true }, "cancel");
const askToDeleteRule = (symbol) => ask({ ruleToDelete: symbol }, "cancel");
const cancelQuestion = (focusKey) => ask({}, focusKey);

// ---------- start ----------

/* The windows move with the clock. Waits while the user is writing or answering. */
function refreshLog() {
  const isBusy = log.draft || log.isChoosingTicker || log.isDeletingLog || log.ruleToDelete;
  if (log.isShown && !isBusy) loadLog();
}

async function initLog() {
  byId("log-toggle").addEventListener("click", () => showLog(!log.isShown));
  byId("log-back").addEventListener("click", () => showLog(false));
  setInterval(refreshLog, LOG_REFRESH_MS);
  watchReturns(onWindowReturn);
  await loadLog();
}
