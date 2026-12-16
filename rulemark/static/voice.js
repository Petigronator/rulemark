"use strict";
/* Reads the user's own messages aloud. Everything happens on this PC; no text is sent out.
     - English: the AI voice, if it is installed on this PC (rulemark/speech.py).
     - Anything else, or without the AI voice: the voices built into Windows.
   No screen code here: rules.js draws the buttons. Loaded before rules.js and app.js. */

const voice = {
  aiInstalled: false,
  chosen: localStorage.getItem("rulemark.voice") === "woman" ? "woman" : "man",
  player: null, // the Audio element that is playing now
  stops: 0, // goes up with every stop, so a reading still in preparation knows it was stopped
};

async function findAiVoice() {
  try {
    const answer = await fetch("/api/speech");
    voice.aiInstalled = (await answer.json()).available === true;
  } catch { /* stays false: the Windows voices are used */ }
}

function chooseVoice(name) {
  stopReading();
  voice.chosen = name;
  localStorage.setItem("rulemark.voice", name);
}

// ---------- which voice reads a text ----------

const NON_LATIN_LETTER = /[^\p{Script=Latin}\p{Script=Common}\p{Script=Inherited}]/u;
const HEBREW_LETTER = /[\u0590-\u05ff]/;

const aiCanRead = (text) => voice.aiInstalled && /[a-z]/i.test(text) && !NON_LATIN_LETTER.test(text);

function windowsVoiceFor(text) {
  const language = HEBREW_LETTER.test(text) ? "he" : "en";
  const voices = window.speechSynthesis?.getVoices() ?? [];
  // localService: runs on this PC. The other voices would send the text to a cloud service.
  return voices.find((v) => v.localService && v.lang.toLowerCase().startsWith(language));
}

const canRead = (text) => aiCanRead(text) || windowsVoiceFor(text) !== undefined;

// ---------- reading ----------

function stopReading() {
  voice.stops++;
  voice.player?.pause();
  voice.player = null;
  window.speechSynthesis?.cancel();
}

/* Call canRead(text) first. onSound is called when the voice starts to be heard.
   Ends normally when the reading was stopped; throws when the AI voice failed. */
async function readAloud(text, onSound = () => {}) {
  stopReading();
  if (aiCanRead(text)) {
    await readWithAi(text, onSound);
  } else {
    readWithWindows(text);
    onSound();
  }
}

function readWithWindows(text) {
  const speech = new SpeechSynthesisUtterance(text);
  speech.voice = windowsVoiceFor(text);
  speech.lang = speech.voice.lang;
  window.speechSynthesis.speak(speech);
}

/* Sentence by sentence: the user hears the first one while the next is being prepared. */
async function readWithAi(text, onSound) {
  const stopsAtStart = voice.stops;
  const wasStopped = () => voice.stops !== stopsAtStart;
  const sentences = splitSentences(text);
  let nextSound = fetchSound(sentences.shift());
  try {
    while (nextSound) {
      const sound = await nextSound;
      if (wasStopped()) return;
      nextSound = sentences.length > 0 ? fetchSound(sentences.shift()) : null;
      nextSound?.catch(() => {}); // a failure is reported when its turn comes
      onSound();
      await playToEnd(sound);
      if (wasStopped()) return;
    }
  } catch (error) {
    if (!wasStopped()) throw error;
  }
}

function splitSentences(text) {
  const parts = text.split(/(?<=[.!?\u2026])\s+|\n+/); // only before a space: 95.50 stays whole
  return parts.filter((part) => /[\p{L}\p{N}]/u.test(part));
}

async function fetchSound(text) {
  const answer = await fetch("/api/speech", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text, voice: voice.chosen }),
  });
  if (!answer.ok) throw new Error(`speech: ${answer.status}`);
  return answer.blob();
}

async function playToEnd(sound) {
  const url = URL.createObjectURL(sound);
  const player = new Audio(url);
  voice.player = player;
  try {
    await new Promise((resolve, reject) => {
      player.onended = resolve;
      player.onpause = resolve; // stopReading() pauses it
      player.onerror = reject;
      player.play().catch(reject);
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}
