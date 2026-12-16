"use strict";
/* Concept I1: a price level you chose, with a message from you to yourself.
   Rules of this screen (legal check): the message starts empty, no level and no wording is
   suggested, and it appears only because the price reached the user's own level.
   Loaded before app.js; uses its helpers (t, el, ltr, num, state) at run time only. */

const OWN_VOICE = false; // recording your own voice is switched off for now: messages are typed and read by a synthetic voice
const MAX_SECONDS = 60; // a recording stops by itself

const mine = {
  list: [],
  recorder: null, // the running MediaRecorder
  asking: false, // waiting for the microphone permission
  startedAt: 0,
  draft: null, // recorded but not saved yet: Blob
  player: null, // the Audio that is playing
  note: null, // text key of the line under the form
  saving: false,
  ai: false, // the AI voice is installed on this PC
  voice: localStorage.getItem("rulemark.voice") === "woman" ? "woman" : "man",
  turn: 0, // goes up with every stop, so speech that is still being prepared knows it is too late
  reachedCount: 0, // how many "level reached" messages came in, to notice one during a refresh
};

// ---------- sound ----------

function stopSound() {
  mine.turn++;
  mine.player?.pause();
  mine.player = null;
  window.speechSynthesis?.cancel();
}

async function playUrl(url) {
  stopSound();
  mine.player = new Audio(url);
  try { await mine.player.play(); } catch (err) {
    if (err.name !== "AbortError") say("rules.error.play"); // AbortError: the user already played another one
  }
}

/* Only voices that run on this PC (localService): the user's words are never sent anywhere. */
function localVoice(text) {
  const lang = /[\u0590-\u05ff]/.test(text) ? "he" : "en";
  return window.speechSynthesis?.getVoices().find((v) => v.localService && v.lang.toLowerCase().startsWith(lang));
}

/* The AI voice speaks English only: Hebrew and other alphabets go to the Windows voices. */
const aiCanRead = (text) => mine.ai && /[a-z]/i.test(text) && !/[^\p{Script=Latin}\p{Script=Common}\p{Script=Inherited}]/u.test(text);

const readKey = (text) => (aiCanRead(text) ? "rules.read_aloud_ai" : "rules.read_aloud");

async function fetchSpeech(text) {
  const r = await fetch("/api/speech", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ text, voice: mine.voice }),
  });
  if (!r.ok) throw new Error(`speech ${r.status}`);
  return URL.createObjectURL(await r.blob());
}

function playToEnd(url) {
  return new Promise((resolve, reject) => {
    mine.player = new Audio(url);
    mine.player.onended = mine.player.onpause = resolve; // onpause: stopped by the user
    mine.player.onerror = reject;
    mine.player.play().catch(reject);
  });
}

/* Sentence by sentence: the first one is heard while the next is being prepared.
   Split only after a space, so 95.50 stays whole. */
async function speakAi(text, btn) {
  stopSound();
  const turn = mine.turn;
  const parts = text.split(/(?<=[.!?\u2026])\s+|\n+/).filter((s) => /[\p{L}\p{N}]/u.test(s));
  if (btn) { btn.dataset.busy = "1"; btn.textContent = t("rules.voice_wait"); }
  const restore = () => {
    if (!btn) return;
    delete btn.dataset.busy;
    btn.textContent = t("rules.read_aloud_ai");
    renderForm(); // the typed text may be different by now
  };
  try {
    let next = fetchSpeech(parts[0]);
    for (let i = 0; i < parts.length; i++) {
      const url = await next;
      if (turn === mine.turn) {
        restore();
        next = i + 1 < parts.length ? fetchSpeech(parts[i + 1]) : null;
        next?.catch(() => {}); // reported when its turn comes
        await playToEnd(url);
      }
      URL.revokeObjectURL(url);
      if (turn !== mine.turn) break;
    }
  } catch {
    if (turn === mine.turn) say("rules.error.ai");
  }
  restore();
}

function readAloud(text, btn) {
  if (aiCanRead(text)) { speakAi(text, btn); return true; }
  stopSound();
  const voice = localVoice(text);
  if (!voice) return false;
  const speech = new SpeechSynthesisUtterance(text);
  speech.voice = voice;
  speech.lang = voice.lang;
  window.speechSynthesis.speak(speech);
  return true;
}

// ---------- recording ----------

async function startRecording() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder?.isTypeSupported("audio/webm")) {
    say("rules.error.mic");
    return;
  }
  stopSound();
  mine.asking = true;
  say("rules.mic_wait");
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch {
    mine.asking = false;
    say("rules.error.mic");
    return;
  }
  mine.asking = false;
  const parts = [];
  const rec = new MediaRecorder(stream, { mimeType: "audio/webm", audioBitsPerSecond: 32000 });
  rec.ondataavailable = (e) => parts.push(e.data);
  rec.onstop = () => {
    stream.getTracks().forEach((track) => track.stop()); // switches the microphone light off
    mine.recorder = null;
    mine.draft = new Blob(parts, { type: "audio/webm" });
    say(null);
  };
  mine.recorder = rec;
  mine.startedAt = performance.now();
  rec.start();
  say(null);
}

const recordedSeconds = () => Math.floor((performance.now() - mine.startedAt) / 1000);

setInterval(() => {
  if (!mine.recorder) return;
  if (recordedSeconds() >= MAX_SECONDS) mine.recorder.stop();
  else renderForm();
}, 250);

const toBase64 = (blob) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(",")[1]);
  reader.onerror = reject;
  reader.readAsDataURL(blob);
});

// ---------- server ----------

async function loadVoice() {
  try { mine.ai = (await (await fetch("/api/speech")).json()).available === true; } catch { /* Windows voices */ }
  renderRules();
}

async function loadRules() {
  const before = mine.reachedCount;
  try {
    const r = await fetch("/api/rules");
    if (r.ok) mine.list = (await r.json()).rules;
    // A level was reached while this answer was on its way, so the answer may be older: ask again.
    if (before !== mine.reachedCount) { loadRules(); return; }
  } catch { /* the next connection loads it again */ }
  renderRules();
}

async function saveRule(event) {
  event.preventDefault();
  if (mine.saving || mine.recorder) return;
  const level = document.getElementById("rule-level");
  const note = document.getElementById("rule-note");
  if (!(Number(level.value) > 0)) { say("rules.error.level"); level.focus(); return; }
  mine.saving = true;
  renderForm();
  let problem = null;
  try {
    const r = await fetch("/api/rules", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ symbol: state.selected, level: Number(level.value), note: note.value,
        audio: mine.draft ? await toBase64(mine.draft) : null }),
    });
    if (!r.ok) {
      const code = `rules.error.${(await r.json()).detail}`;
      problem = hasText(code) ? code : "rules.error.save";
    }
  } catch { problem = "rules.error.save"; }
  mine.saving = false;
  if (problem) { say(problem); return; } // the recording and the text stay, to try again
  level.value = note.value = "";
  mine.draft = null;
  stopSound();
  say("rules.saved");
  loadRules();
}

async function changeRule(method, path) {
  stopSound();
  try { await fetch(path, { method }); } catch { /* the list below shows what is really saved */ }
  await loadRules();
}

function ruleReached(rule) {
  mine.reachedCount++;
  mine.list = mine.list.some((r) => r.id === rule.id)
    ? mine.list.map((r) => (r.id === rule.id ? rule : r)) : [...mine.list, rule];
  renderRules();
}

// ---------- drawing ----------

function say(key) { mine.note = key; renderForm(); }

function button(key, onClick, cls = "btn") {
  const b = el("button", t(key), cls);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

function renderForm() {
  const recording = mine.recorder != null;
  document.getElementById("rule-level-label").textContent = t("rules.level", { symbol: state.selected ?? "" });
  const rec = document.getElementById("rule-record");
  rec.textContent = recording ? t("rules.stop_recording", { s: recordedSeconds(), max: MAX_SECONDS })
    : t(mine.draft ? "rules.record_again" : "rules.record");
  rec.hidden = !OWN_VOICE;
  rec.disabled = mine.asking || mine.saving;
  rec.classList.toggle("recording", recording);
  for (const id of ["rule-listen", "rule-discard"]) document.getElementById(id).hidden = recording || !mine.draft;
  document.getElementById("rule-voice").hidden = !mine.ai;
  document.querySelectorAll("[data-voice]").forEach((b) => {
    b.classList.toggle("active", b.dataset.voice === mine.voice);
    b.setAttribute("aria-pressed", String(b.dataset.voice === mine.voice));
  });
  const preview = document.getElementById("rule-preview");
  const typed = document.getElementById("rule-note").value;
  if (!preview.dataset.busy) preview.textContent = t(readKey(typed.trim() || "a")); // empty: as for English
  preview.disabled = recording || !typed.trim();
  document.getElementById("rule-save").disabled = recording || mine.asking || mine.saving;
  const line = document.getElementById("rule-status");
  const text = mine.note ? t(mine.note) : "";
  if (line.textContent !== text) line.textContent = text;
}

/* Play buttons for one saved message: the user's own voice, or the text read by the PC. */
function soundButtons(rule) {
  const out = [];
  if (rule.has_audio) out.push(button("rules.play", () => playUrl(`/api/rules/${rule.id}/audio`)));
  else if (rule.note && (aiCanRead(rule.note) || localVoice(rule.note))) out.push(button(readKey(rule.note), (e) => readAloud(rule.note, e.currentTarget)));
  return out;
}

function noteText(rule) {
  const q = el("blockquote", rule.note, "my-words");
  q.dir = "auto";
  return q;
}

const marketTime = (seconds) => new Date(seconds * 1000).toISOString().slice(11, 16);

function renderRules() {
  renderForm();
  const listBox = document.getElementById("rule-list");
  listBox.replaceChildren();
  for (const rule of mine.list) {
    const li = el("li");
    const line = el("div", null, "rule-line");
    const what = el("span");
    what.append(ltr(rule.symbol), document.createTextNode(" "), ltr(num(rule.level)));
    const status = rule.reached ? t("rules.reached_at", { time: marketTime(rule.reached) }) : t(`rules.waiting_${rule.direction}`);
    const actions = el("span", null, "rule-actions");
    const del = button("rules.delete", () => changeRule("DELETE", `/api/rules/${rule.id}`));
    del.setAttribute("aria-label", `${t("rules.delete")} ${rule.symbol} ${num(rule.level)}`);
    actions.append(...soundButtons(rule), del);
    line.append(what, el("span", status, "muted"), actions);
    li.appendChild(line);
    if (rule.note) li.appendChild(noteText(rule));
    listBox.appendChild(li);
  }
  document.getElementById("rule-none").hidden = mine.list.length > 0;
  document.getElementById("rule-delete-all").hidden = mine.list.length < 2;

  const waiting = mine.list.filter((r) => r.reached && !r.seen);
  const box = document.getElementById("reached-body");
  box.replaceChildren();
  for (const rule of waiting) {
    const item = el("div", null, "reached-item");
    const head = el("p");
    head.append(ltr(rule.symbol), document.createTextNode(": "),
      document.createTextNode(t(rule.note || rule.has_audio ? "rules.reached" : "rules.reached_empty", { level: `\u2066${num(rule.level)}\u2069`, time: marketTime(rule.reached) })));
    item.appendChild(head);
    if (rule.note) item.appendChild(noteText(rule));
    const actions = el("div", null, "rule-actions");
    actions.append(...soundButtons(rule), button("rules.close", () => changeRule("PUT", `/api/rules/${rule.id}/seen`)));
    item.appendChild(actions);
    box.appendChild(item);
  }
  document.getElementById("reached-panel").hidden = waiting.length === 0;
}

/* Hear the typed message before saving it. */
function previewNote() {
  say(readAloud(document.getElementById("rule-note").value, document.getElementById("rule-preview")) ? null : "rules.error.voice");
}

function hearExample() {
  const text = t("rules.example_text");
  const line = document.getElementById("rule-example-text");
  line.textContent = `${t("rules.example_label")} ${text}`;
  line.hidden = false;
  readAloud(text);
}

function initRules() {
  document.getElementById("rule-form").addEventListener("submit", saveRule);
  document.querySelectorAll("[data-voice]").forEach((b) => b.addEventListener("click", () => {
    stopSound();
    mine.voice = b.dataset.voice;
    localStorage.setItem("rulemark.voice", mine.voice);
    renderForm();
  }));
  loadVoice();
  document.getElementById("rule-note").addEventListener("input", renderForm);
  document.getElementById("rule-preview").addEventListener("click", previewNote);
  document.getElementById("rule-record").addEventListener("click", () => (mine.recorder ? mine.recorder.stop() : startRecording()));
  document.getElementById("rule-listen").addEventListener("click", () => playUrl(URL.createObjectURL(mine.draft)));
  document.getElementById("rule-discard").addEventListener("click", () => { stopSound(); mine.draft = null; say(null); });
  document.getElementById("rule-delete-all").addEventListener("click", () => {
    if (window.confirm(t("rules.delete_all_confirm"))) changeRule("DELETE", "/api/rules");
  });
  document.getElementById("rule-example").addEventListener("click", hearExample);
  window.speechSynthesis?.addEventListener?.("voiceschanged", renderRules); // voices arrive late
}
