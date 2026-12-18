"use strict";
/* Draws the viewing log (concept I2) and its first question, from what log.js holds.
   Every number is the length of the list behind it. All tickers and all numbers look the same:
   no colour, symbol or order may say that a number is good or bad. */

/* focusKey: where the keyboard goes; without it, it stays on the button it was on. */
function renderLog(focusKey = document.activeElement?.dataset.focusKey) {
  if (!log.data) return;
  const isUnanswered = log.data.answer === null;
  byId("log-question").hidden = !isUnanswered || log.askLater;
  byId("log-question").replaceChildren(...(isUnanswered ? questionParts("log.until_answer") : []));

  byId("main").classList.toggle("showing-log", log.isShown);
  byId("log-screen").hidden = !log.isShown;
  byId("log-toggle").classList.toggle("active", log.isShown);
  byId("log-toggle").setAttribute("aria-pressed", String(log.isShown));
  byId("log-body").replaceChildren(...(log.isShown ? logParts() : []));

  if (focusKey) document.querySelector(`[data-focus-key="${focusKey}"]:not([hidden] *)`)?.focus();
}

function logParts() {
  const { data } = log;
  if (!data.readable) return [log.isDeletingLog ? deleteLogQuestion() : unreadablePanel()];
  if (data.answer === null) {
    return [logPanel(...questionParts("log.not_answered")), ...ruleCards()];
  }
  if (data.started === null) return [neverRecordedPanel(), ...ruleCards()];
  return [log.isDeletingLog ? deleteLogQuestion() : statusPanel(), explanationPanel(), ...countCards()];
}

// ---------- building blocks ----------

function logPanel(...parts) {
  const panel = el("div", null, "log-panel");
  panel.append(...parts);
  if (log.errorKey && !log.draft) panel.append(errorLine());
  return panel;
}

function errorLine() {
  const line = el("p", log.errorKey ? t(log.errorKey) : "");
  line.setAttribute("role", "status");
  return line;
}

function logButton(key, onClick, focusKey = key) {
  const button = actionButton(t(key), onClick);
  button.dataset.focusKey = focusKey;
  return button;
}

function buttonRow(...buttons) {
  const row = el("div", null, "rule-actions");
  row.append(...buttons);
  return row;
}

const moment = (ms) => `${pcDate(ms)}, ${pcClock(ms)}`;

// ---------- the first question ----------

function questionParts(statusKey) {
  const { edition, keep_days: days } = log.data;
  const answers = buttonRow(
    logButton("log.yes", () => setRecording(true)),
    logButton("log.no", () => setRecording(false)),
  );
  const later = logButton("log.ask_later", askNextTime);
  later.className = "quiet-link";
  answers.append(later);
  return [
    el("h3", t("log.question")),
    el("p", t(`log.question_text.${edition}`, { days })),
    el("p", t(statusKey), "muted"),
    answers,
  ];
}

// ---------- the panels above the cards ----------

function unreadablePanel() {
  return logPanel(el("p", t("log.unreadable")), buttonRow(
    logButton("log.try_again", () => loadLog()),
    logButton("log.delete", askToDeleteLog, "delete-log"),
  ));
}

function neverRecordedPanel() {
  const text = `${t("log.recording_off")} ${t("log.never_recorded")}`;
  return logPanel(el("p", text), buttonRow(logButton("log.start", () => setRecording(true), "recording")));
}

function statusPanel() {
  const isOn = log.data.answer;
  return logPanel(el("p", statusSentences().join(" ")), buttonRow(
    logButton(isOn ? "log.stop" : "log.start", () => setRecording(!isOn), "recording"),
    logButton("log.delete", askToDeleteLog, "delete-log"),
  ));
}

function statusSentences() {
  const { data } = log;
  const nothingCounted = data.cards.every((card) => Object.values(card.times).every((times) => times.length === 0));
  const justDeleted = data.deleted !== null && nothingCounted;
  const sentences = [t(data.answer ? "log.recording_on" : "log.recording_off")];
  if (justDeleted) {
    sentences.unshift(t("log.deleted", { time: moment(data.deleted) }));
    if (data.cards.length > 0) sentences.push(t("log.rules_kept"));
  } else {
    sentences.push(t("log.starts", { time: moment(data.started) }));
  }
  sentences.push(...data.pauses.map(pauseSentence));
  sentences.push(t("log.stored"), t(`log.erased.${data.edition}`, { days: data.keep_days }));
  return sentences;
}

function pauseSentence(pause) {
  if (pause.to === null) return t("log.pause_now", { from: moment(pause.from) });
  return t("log.pause", { from: moment(pause.from), to: moment(pause.to) });
}

function explanationPanel() {
  return logPanel(el("p", t("log.honesty")), el("p", t("log.one_second")));
}

function deleteLogQuestion() {
  return logPanel(el("h3", t("log.delete_question")), el("p", t("log.delete_text")), buttonRow(
    logButton("log.delete_yes", deleteLog),
    logButton("log.cancel", () => cancelQuestion("delete-log"), "cancel"),
  ));
}

// ---------- the cards ----------

/* While nothing is recorded: one card for every ticker of the watchlist, with its rule only. */
function ruleCards() {
  const symbols = new Set([...state.rows.keys(), ...log.data.cards.map((card) => card.symbol)]);
  return [el("h3", t("log.my_rules")), ...[...symbols].sort().map((symbol) => tickerCard(symbol, ruleOf(symbol)))];
}

function countCards() {
  const cards = [...log.data.cards];
  const { draft } = log;
  if (draft && !cards.some((card) => card.symbol === draft.symbol)) {
    cards.push({ symbol: draft.symbol, rule: null, times: {} }); // a first rule for another ticker
    cards.sort((a, b) => (a.symbol < b.symbol ? -1 : 1));
  }
  if (cards.length === 0) {
    return [logPanel(el("p", t("log.empty")), el("p", t("log.empty_hint"), "muted")), otherTicker()];
  }
  return [...cards.map((card) => tickerCard(card.symbol, card.rule, card.times)), otherTicker()];
}

function tickerCard(symbol, rule, times) {
  const head = el("div", null, "card-head");
  const title = el("h3", null, "card-symbol");
  title.append(ltr(symbol));
  head.append(title, el("span", state.rows.get(symbol)?.name, "card-name"));

  const body = el("div", null, "log-card-body");
  if (times) body.append(countSentences(symbol, times));
  body.append(ruleBox(symbol, rule));

  const card = el("article", null, "log-card");
  card.append(head, body);
  if (times) card.append(timeLists(symbol, times));
  return card;
}

function countSentences(symbol, times) {
  const sentences = el("div");
  for (const span of log.data.windows) {
    const format = span.id === "7d" ? moment : pcClock;
    const range = { from: format(span.from), to: format(span.to) };
    const count = (times[span.id] ?? []).length;
    const howOften = count === 1 ? t("log.times_one") : t("log.times_many", { n: count });
    sentences.append(el("p", span.recorded
      ? t(`log.count.${span.id}`, { symbol, times: howOften, ...range })
      : t(`log.off.${span.id}`, range)));
  }
  return sentences;
}

// ---------- the times behind the numbers ----------

function timeLists(symbol, times) {
  const details = el("details", null, "log-times");
  details.open = log.openTimes.has(symbol);
  details.addEventListener("toggle", () => {
    if (details.open) log.openTimes.add(symbol);
    else log.openTimes.delete(symbol);
  });
  const summary = el("summary", t("log.show_times"));
  summary.dataset.focusKey = `times-${symbol}`;
  details.append(summary);
  for (const span of log.data.windows) details.append(...timeList(span.id, times[span.id] ?? []));
  return details;
}

function timeList(id, times) {
  const label = t(`log.list.${id}`);
  if (times.length === 0 || id !== "7d") return [timeLine(`${label}:`, times)];
  const days = Map.groupBy(times, pcDate);
  const lines = [...days].reverse().map(([day, ofDay]) => timeLine(`${day} (${ofDay.length})`, ofDay));
  return [el("p", label, "log-times-label"), ...lines];
}

function timeLine(label, times) {
  const line = el("p");
  line.append(el("span", label, "log-times-label"), " ", times.map(pcClockSeconds).join(", ") || t("log.no_times"));
  return line;
}

// ---------- "My rule" ----------

const ruleOf = (symbol) => log.data.cards.find((card) => card.symbol === symbol)?.rule ?? null;

function ruleBox(symbol, rule) {
  const box = el("div", null, "log-rule");
  if (log.draft?.symbol === symbol) box.append(...ruleEditor(symbol));
  else if (log.ruleToDelete === symbol) box.append(...deleteRuleQuestion(symbol));
  else if (rule) box.append(...savedOwnRule(symbol, rule));
  else box.append(el("p", t("log.rule_none"), "muted"), buttonRow(writeButton("log.rule_write", symbol)));
  return box;
}

function writeButton(key, symbol, text) {
  const button = logButton(key, () => writeRule(symbol, text), `rule-${symbol}`);
  button.setAttribute("aria-label", `${t(key)} ${symbol}`);
  return button;
}

function savedOwnRule(symbol, rule) {
  const words = el("blockquote", rule.text, "my-words");
  words.dir = "auto";
  const deleteButton = logButton("log.rule_delete", () => askToDeleteRule(symbol), `delete-${symbol}`);
  deleteButton.setAttribute("aria-label", `${t("log.rule_delete")} ${symbol}`);
  return [
    words,
    el("p", t("log.rule_saved", { date: pcDate(rule.saved) }), "muted"),
    buttonRow(writeButton("log.rule_edit", symbol, rule.text), deleteButton),
  ];
}

function deleteRuleQuestion(symbol) {
  return [el("p", t("log.rule_delete_question", { symbol })), buttonRow(
    logButton("log.rule_delete", () => deleteOwnRule(symbol)),
    logButton("log.cancel", () => cancelQuestion(`delete-${symbol}`), "cancel"),
  ), errorLine()];
}

function ruleEditor(symbol) {
  const label = el("label", t("log.rule_title", { symbol }));
  label.htmlFor = "own-rule";
  const field = el("textarea");
  Object.assign(field, { id: "own-rule", rows: 4, maxLength: OWN_RULE_MAX, dir: "auto", value: log.draft.text });
  field.dataset.focusKey = "draft";
  const length = el("p", null, "muted");
  const save = logButton("log.rule_save", saveDraft);
  const cancel = logButton("log.cancel", () => cancelQuestion(`rule-${symbol}`), "cancel");

  const showLength = () => {
    length.textContent = t("log.rule_length", { n: field.value.length, max: OWN_RULE_MAX });
    save.disabled = field.value.trim() === "";
  };
  field.addEventListener("input", () => {
    log.draft.text = field.value;
    showLength();
  });
  showLength();
  return [label, field, length, el("p", t("log.rule_hint"), "muted"), buttonRow(save, cancel), errorLine()];
}

/* "Write a rule for another ticker": the watchlist tickers without a rule, none of them marked. */
function otherTicker() {
  if (!log.isChoosingTicker) return buttonRow(logButton("log.rule_write_other", chooseTicker));
  const withoutRule = [...state.rows.keys()].filter((symbol) => !ruleOf(symbol)).sort();
  const buttons = withoutRule.map((symbol) => {
    const button = actionButton(symbol, () => writeRule(symbol));
    button.dataset.focusKey = "choice"; // the keyboard goes to the first one
    return button;
  });
  return logPanel(el("p", t("log.rule_write_other")), buttonRow(
    ...buttons, logButton("log.cancel", () => cancelQuestion("log.rule_write_other"), "cancel"),
  ));
}
