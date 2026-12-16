"use strict";
/* The "My levels and messages" screen (concept I1): a price level you chose, with a message
   from you to yourself.
   Product rules (legal check): the message starts empty, no level and no wording is suggested,
   and a message appears only because the price reached the user's own level.
   Uses voice.js, and the helpers of app.js (t, el, ltr, num, hasText, state) at run time only. */

const rules = {
  list: [],
  statusKey: null, // text key of the line under the form
  saving: false,
  reachedCount: 0, // "level reached" messages so far, to notice one that arrives during a reload
};

const byId = (id) => document.getElementById(id);

// ---------- server ----------

async function loadRules() {
  const reachedBefore = rules.reachedCount;
  try {
    const answer = await fetch("/api/rules");
    if (answer.ok) rules.list = (await answer.json()).rules;
  } catch { /* the next connection loads them again */ }
  if (reachedBefore !== rules.reachedCount) {
    await loadRules(); // a level was reached meanwhile, so this answer may be older than that
    return;
  }
  renderRules();
}

async function saveRule(event) {
  event.preventDefault();
  if (rules.saving) return;
  const level = byId("rule-level");
  const note = byId("rule-note");
  if (!(Number(level.value) > 0)) {
    showStatus("rules.error.level");
    level.focus();
    return;
  }
  rules.saving = true;
  renderForm();
  const errorKey = await postRule({ symbol: state.selected, level: Number(level.value), note: note.value });
  rules.saving = false;
  if (errorKey) {
    showStatus(errorKey); // the form keeps its content, to try again
    return;
  }
  level.value = "";
  note.value = "";
  stopReading();
  showStatus("rules.saved");
  await loadRules();
}

/* Returns the text key of the problem, or null when the rule was saved. */
async function postRule(rule) {
  try {
    const answer = await fetch("/api/rules", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(rule),
    });
    if (answer.ok) return null;
    const key = `rules.error.${(await answer.json()).detail}`;
    return hasText(key) ? key : "rules.error.save";
  } catch {
    return "rules.error.save";
  }
}

async function changeRules(method, path) {
  stopReading();
  try { await fetch(path, { method }); } catch { /* the reload below shows what is really saved */ }
  await loadRules();
}

const deleteRule = (rule) => changeRules("DELETE", `/api/rules/${rule.id}`);
const closeMessage = (rule) => changeRules("PUT", `/api/rules/${rule.id}/seen`);

function deleteAllRules() {
  if (window.confirm(t("rules.delete_all_confirm"))) changeRules("DELETE", "/api/rules");
}

/* Called by app.js when the server reports that the price reached a level. */
function ruleReached(reached) {
  rules.reachedCount++;
  const others = rules.list.filter((rule) => rule.id !== reached.id);
  rules.list = [...others, reached].sort((a, b) => a.id - b.id);
  renderRules();
}

// ---------- reading aloud ----------

const readLabel = (text) => t(aiCanRead(text) ? "rules.read_aloud_ai" : "rules.read_aloud");

async function readWithButton(text, button) {
  if (button.dataset.preparing) return;
  if (!canRead(text)) {
    showStatus("rules.error.no_voice");
    return;
  }
  const showReady = () => {
    delete button.dataset.preparing;
    button.textContent = readLabel(text);
    renderForm();
  };
  button.dataset.preparing = "true";
  button.textContent = t("rules.voice_wait");
  showStatus(null);
  try {
    await readAloud(text, showReady);
  } catch {
    showStatus("rules.error.ai_voice");
  } finally {
    showReady();
  }
}

async function hearExample() {
  const text = t("rules.example_text");
  byId("rule-example-text").textContent = `${t("rules.example_label")} ${text}`;
  byId("rule-example-text").hidden = false;
  if (!canRead(text)) return; // the example is on the screen as text
  try { await readAloud(text); } catch { showStatus("rules.error.ai_voice"); }
}

// ---------- drawing: the form ----------

function showStatus(key) {
  rules.statusKey = key;
  renderForm();
}

function renderForm() {
  byId("rule-level-label").textContent = t("rules.level", { symbol: state.selected ?? "" });
  byId("rule-save").disabled = rules.saving;
  renderVoiceChoice();
  renderPreviewButton();
  const status = rules.statusKey ? t(rules.statusKey) : "";
  if (byId("rule-status").textContent !== status) byId("rule-status").textContent = status; // read out once
}

const voiceButtons = () => document.querySelectorAll("[data-voice]");

function renderVoiceChoice() {
  byId("rule-voice").hidden = !voice.aiInstalled;
  for (const button of voiceButtons()) {
    const chosen = button.dataset.voice === voice.chosen;
    button.classList.toggle("active", chosen);
    button.setAttribute("aria-pressed", String(chosen));
  }
}

function renderPreviewButton() {
  const button = byId("rule-preview");
  const typed = byId("rule-note").value.trim();
  button.disabled = typed === "";
  if (button.dataset.preparing) return; // it says "Preparing the voice"
  button.textContent = readLabel(typed || t("rules.example_text")); // empty: as for the screen language
}

// ---------- drawing: saved levels and reached messages ----------

function renderRules() {
  renderForm();
  byId("rule-list").replaceChildren(...rules.list.map(savedRule));
  byId("rule-none").hidden = rules.list.length > 0;
  byId("rule-delete-all").hidden = rules.list.length < 2;

  const unread = rules.list.filter((rule) => rule.reached && !rule.seen);
  byId("reached-body").replaceChildren(...unread.map(reachedMessage));
  byId("reached-panel").hidden = unread.length === 0;
}

function savedRule(rule) {
  const name = el("span");
  name.append(ltr(rule.symbol), " ", ltr(num(rule.level)));
  const status = rule.reached
    ? t("rules.reached_at", { time: marketTime(rule.reached) })
    : t(`rules.waiting_${rule.direction}`);
  const deleteButton = actionButton(t("rules.delete"), () => deleteRule(rule));
  deleteButton.setAttribute("aria-label", `${t("rules.delete")} ${rule.symbol} ${num(rule.level)}`);
  const actions = el("span", null, "rule-actions");
  actions.append(...readButtons(rule), deleteButton);

  const line = el("div", null, "rule-line");
  line.append(name, el("span", status, "muted"), actions);
  const item = el("li");
  item.append(line, ...noteText(rule));
  return item;
}

function reachedMessage(rule) {
  const key = rule.note ? "rules.reached" : "rules.reached_empty";
  const level = `\u2066${num(rule.level)}\u2069`; // keeps the number left-to-right in Hebrew
  const headline = el("p");
  headline.append(ltr(rule.symbol), ": ", t(key, { level, time: marketTime(rule.reached) }));
  const actions = el("div", null, "rule-actions");
  actions.append(...readButtons(rule), actionButton(t("rules.close"), () => closeMessage(rule)));

  const item = el("div", null, "reached-item");
  item.append(headline, ...noteText(rule), actions);
  return item;
}

/* These two return a list with one element, or an empty list when there is nothing to show. */
function noteText(rule) {
  if (!rule.note) return [];
  const quote = el("blockquote", rule.note, "my-words");
  quote.dir = "auto";
  return [quote];
}

function readButtons(rule) {
  if (!rule.note || !canRead(rule.note)) return [];
  const button = actionButton(readLabel(rule.note), () => readWithButton(rule.note, button));
  return [button];
}

function actionButton(label, onClick) {
  const button = el("button", label, "btn");
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

const marketTime = (seconds) => new Date(seconds * 1000).toISOString().slice(11, 16);

// ---------- start, and changes from app.js ----------

function rulesLanguageChanged() {
  byId("rule-example-text").hidden = true; // it was in the other language
  renderRules();
}

async function initRules() {
  byId("rule-form").addEventListener("submit", saveRule);
  byId("rule-note").addEventListener("input", renderForm);
  byId("rule-preview").addEventListener("click", () => readWithButton(byId("rule-note").value, byId("rule-preview")));
  byId("rule-example").addEventListener("click", hearExample);
  byId("rule-delete-all").addEventListener("click", deleteAllRules);
  for (const button of voiceButtons()) {
    button.addEventListener("click", () => {
      chooseVoice(button.dataset.voice);
      renderForm();
    });
  }
  window.speechSynthesis?.addEventListener?.("voiceschanged", renderRules); // Windows voices load late
  await findAiVoice();
  renderRules();
}
