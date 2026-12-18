"use strict";
/* What every part of the screen needs to know. Each part keeps its own details in its own file. */

const LANGS = ["en", "he"];

const state = {
  lang: LANGS.includes(localStorage.getItem("rulemark.lang")) ? localStorage.getItem("rulemark.lang") : "en",
  texts: {}, // i18n.json: language -> key -> text
  status: null, // data source, benchmark index and session, from the server
  rows: new Map(), // symbol -> its latest numbers from the server
  selected: null, // the symbol the chart, the metrics and the level form are about
};

const selectedRow = () => state.rows.get(state.selected);
