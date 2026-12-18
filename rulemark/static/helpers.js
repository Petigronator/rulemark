"use strict";
/* Small helpers used everywhere: texts, page elements, formats of numbers, dates and times. */

// ---------- texts (i18n.json) ----------

/* The text of a key in the user's language, with {name} filled in from params. */
function t(key, params = {}) {
  const text = state.texts[state.lang]?.[key] ?? state.texts.en?.[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => params[name] ?? `{${name}}`);
}

const hasText = (key) => key in (state.texts[state.lang] ?? {});

// ---------- page elements ----------

const byId = (id) => document.getElementById(id);

/* Uses textContent, never HTML: names and messages from outside cannot become code. */
function el(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

/* A symbol, number or name that stays left-to-right inside a Hebrew sentence. */
function ltr(text) {
  const element = el("bdi", text);
  element.dir = "ltr";
  return element;
}

function actionButton(label, onClick) {
  const button = el("button", label, "btn");
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

// ---------- number formats ----------

const orNotAvailable = (value, format) => (value == null ? t("metric.not_available") : format(value));

const num = (value, digits = 2) => orNotAvailable(value, (v) => v.toFixed(digits));
const pct = (value, digits = 1) => orNotAvailable(value, (v) => `${(v * 100).toFixed(digits)}%`);
const signedPct = (value, digits = 2) =>
  orNotAvailable(value, (v) => `${v >= 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`);

// ---------- dates and times, by the clock of this PC ----------

const twoDigits = (value) => String(value).padStart(2, "0");

/* 18.12.2026, always with the year */
function pcDate(ms) {
  const date = new Date(ms);
  return `${twoDigits(date.getDate())}.${twoDigits(date.getMonth() + 1)}.${date.getFullYear()}`;
}

function pcClock(ms) {
  const time = new Date(ms);
  return `${twoDigits(time.getHours())}:${twoDigits(time.getMinutes())}`;
}

const pcClockSeconds = (ms) => `${pcClock(ms)}:${twoDigits(new Date(ms).getSeconds())}`;
