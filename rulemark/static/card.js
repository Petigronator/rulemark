"use strict";
/* The ticker ID card: what a symbol really is, and which similar symbols exist.
   Everything on it is facts from the reference lists, shown the same way for every ticker:
   no highlight, no default, no "did you mean". */

const card = {
  content: null, // { loading: symbol } | { error: code } | { data }; null = closed
  lookups: 0, // the newest lookup wins if several are in flight
};

const CARD_ERRORS = { 422: "invalid", 503: "unavailable" };

function initCard() {
  byId("lookup").addEventListener("submit", (event) => {
    event.preventDefault();
    openCard(byId("lookup-input").value);
  });
  byId("card-close").addEventListener("click", closeCard);
}

async function openCard(raw) {
  const symbol = raw.trim().replaceAll("/", "."); // BRK/B: a slash would break the address
  if (!symbol) return;
  const lookup = ++card.lookups;
  showCard({ loading: symbol });
  const content = await fetchCard(symbol);
  if (lookup === card.lookups) showCard(content); // else the user looked up something newer
}

async function fetchCard(symbol) {
  try {
    const answer = await fetch(`/api/ticker/${encodeURIComponent(symbol)}/card`);
    return answer.ok ? { data: await answer.json() } : { error: CARD_ERRORS[answer.status] ?? "generic" };
  } catch {
    return { error: "generic" };
  }
}

function closeCard() {
  card.lookups++; // an answer still on its way must not open the card again
  showCard(null);
}

function showCard(content) {
  card.content = content;
  renderCard();
}

// ---------- drawing ----------

function renderCard() {
  byId("card-panel").hidden = card.content === null;
  byId("card-body").replaceChildren(...cardParts(card.content));
}

function cardParts(content) {
  if (!content) return [];
  if (content.loading) return [el("p", t("card.loading"), "muted")];
  if (content.error) return [el("p", t(`card.error.${content.error}`), "muted")];
  const { data } = content;
  return [
    cardHead(data),
    ...data.notes.map((note) => el("p", t(`card.note.${note}`), "card-note")),
    ...(data.found ? cardFacts(data) : [el("p", t("card.not_found", { symbol: data.symbol }))]),
    ...similarTickers(data.similar),
    el("p", `${t("card.source")}: ${data.sources.map(sourceText).join("; ")}`, "card-source"),
    el("p", t("card.disclaimer"), "card-source"),
  ];
}

function cardHead(data) {
  const head = el("div", null, "card-head");
  head.append(el("span", data.symbol, "card-symbol"));
  if (data.name) head.append(companyName(data.name, "card-name"));
  return head;
}

function companyName(name, className) {
  const element = el("span", name, className);
  element.dir = "auto";
  return element;
}

function sourceText(source) {
  const name = t(`card.source.${source.id}`);
  return source.as_of ? `${name}, ${t("card.asof", { date: source.as_of })}` : name;
}

// ---------- drawing: the facts ----------

function cardFacts(data) {
  const facts = el("dl", null, "facts");
  const type = data.asset_type;
  facts.append(
    ...fact("name", companyName(data.name)),
    ...fact("exchange", el("span", data.exchange ?? t("card.exchange.none"))),
    ...fact("type", el("span", t(`card.type.${type.type}`)), reason(t(`card.basis.${type.basis}`, { word: type.matched ?? "" }))),
    ...fact("leverage", ...leverageContent(data.leverage, data.leverage_checked)),
    ...fact("class", el("span", data.share_class ?? t("card.class.none"))),
    ...fact("same_company", sameCompany(data.same_company)),
  );
  return data.test_issue ? [facts, el("p", t("card.test_issue"), "card-note")] : [facts];
}

/* One line of the list: its name (text key card.field.<field>) and its content. */
function fact(field, ...content) {
  const value = el("dd");
  value.append(...content);
  return [el("dt", t(`card.field.${field}`)), value];
}

const reason = (text) => el("span", text, "why");

function leverageContent(leverage, wasChecked) {
  if (!wasChecked) return [el("span", t("card.lev.not_checked"))];
  if (!leverage) return [el("span", t("card.lev.none"))];
  const { matched } = leverage;
  if (leverage.unclear) return [el("span", t("card.lev.unclear", { matched }))];
  return [
    el("span", t(`card.lev.${leverageKind(leverage)}`)),
    reason(t("card.lev.reason", { matched })),
    reason(multipleText(leverage)),
  ];
}

function leverageKind(leverage) {
  if (leverage.leveraged && leverage.inverse) return "both";
  return leverage.inverse ? "inverse" : "leveraged";
}

function multipleText({ multiple, issuer }) {
  if (multiple == null) return t("card.lev.no_multiple");
  // "-3x" must stay one left-to-right unit inside a Hebrew sentence, with its sign in front.
  const isolated = `\u2066${multiple}x\u2069`;
  return issuer
    ? t("card.lev.multiple", { issuer, multiple: isolated })
    : t("card.lev.multiple_generic", { multiple: isolated });
}

function sameCompany(tickers) {
  if (tickers.length === 0) return el("span", t("card.same.none"));
  const list = el("ul");
  for (const ticker of tickers) {
    const name = el("span");
    name.append(ltr(ticker.symbol), " ", ltr(ticker.name));
    const item = el("li");
    item.append(name, reason(`${t(`card.type.short.${ticker.asset_type}`)}, ${t(`card.same.${ticker.basis}`)}`));
    list.append(item);
  }
  return list;
}

// ---------- drawing: similar tickers ----------

const SIMILAR_COLUMNS = ["col.symbol", "card.col.name", "card.col.exchange", "card.col.type", "card.col.rules"];

/* Alphabetical, as the server sends them; every row looks the same. */
function similarTickers(tickers) {
  const heading = [el("h3", t("card.similar.title")), el("p", t("card.similar.note"), "card-note")];
  if (tickers.length === 0) return [...heading, el("p", t("card.similar.none"), "muted")];
  const table = el("table", null, "similar");
  table.createTHead().insertRow().append(...SIMILAR_COLUMNS.map((key) => el("th", t(key))));
  table.createTBody().append(...tickers.map(similarRow));
  const wrap = el("div", null, "table-wrap similar-wrap");
  wrap.append(table);
  return [...heading, wrap];
}

function similarRow(ticker) {
  const symbol = el("td", null, "sym-cell");
  symbol.append(openCardButton(ticker.symbol));
  const name = el("td", ticker.name);
  name.dir = "auto";
  const matchedRules = el("td");
  matchedRules.append(...ticker.rules.map((rule) => el("div", t(`card.rule.${rule.id}`, rule.params))));

  const row = el("tr");
  row.append(symbol, name, el("td", ticker.exchange ?? t("card.exchange.none")),
    el("td", t(`card.type.short.${ticker.asset_type}`)), matchedRules);
  return row;
}

function openCardButton(symbol) {
  const button = el("button", symbol, "link-btn");
  button.type = "button";
  button.addEventListener("click", () => {
    byId("lookup-input").value = symbol;
    openCard(symbol);
  });
  return button;
}
