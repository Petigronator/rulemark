"""The ticker ID card (W7): facts about one ticker, plus tickers that look like it.

Product rules this file enforces (legal check 2026-12-14, section "W7" and section 6):
  - Facts only, the same for every user. No score, rank, popularity or size anywhere.
  - "Similar tickers" are for identification: sorted alphabetically, every row in the
    same shape, one or more named rules per row, no default, no highlight, never a
    "did you mean". The rules look at spelling and names only, never at prices or volume.
  - Leveraged / inverse is stated from the NAME, with the matched words shown. When no
    rule matches, the card says "not identified from the name", never "not leveraged".

The card is plain data (ids and parameters). All words the user reads live in
static/i18n.json, in English and Hebrew, and are checked against the banned-word list.
"""
from __future__ import annotations

import re

from rulemark.refdata import RefIndex, Security, normalize_symbol
from rulemark.textnorm import (
    all_caps_tokens,
    core_name,
    first_word,
    name_words,
    share_class,
)

_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.$^]{0,11}$")

# Every id the card can send. The front end turns each into words (i18n.json, both
# languages); tests/test_ui_text.py fails if one of them has no text.
RULE_IDS = (
    "one_letter_different", "two_letters_swapped", "contained_in", "contains",
    "first_word_of_name", "first_word_of_your_name", "same_issuer_family",
    "fund_name_contains", "name_contains_ticker",
)
ASSET_TYPES = ("stock", "etf", "other", "unknown")
ASSET_BASES = ("etf_flag", "etf_flag_n", "common_wording", "name_word", "symbol_suffix", "source_has_no_type")
SAME_COMPANY_BASES = ("sec_cik", "company_name")


# ---------- edit distance 1 and subsequences (stdlib only, no new package) ----------

def edit_kind(a: str, b: str) -> str | None:
    """How `b` differs from `a` if the Damerau-Levenshtein distance is exactly 1, else None.

    'substitution' = one letter different, 'swap' = two neighbouring letters exchanged,
    'insertion' = b has one extra letter, 'deletion' = b lacks one letter.
    """
    if a == b:
        return None
    la, lb = len(a), len(b)
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return "substitution"
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return "swap"
        return None
    if abs(la - lb) != 1:
        return None
    short, long_ = (a, b) if la < lb else (b, a)
    if any(long_[:i] + long_[i + 1:] == short for i in range(len(long_))):
        return "insertion" if la < lb else "deletion"
    return None


def is_subsequence(short: str, long_: str) -> bool:
    it = iter(long_)
    return all(ch in it for ch in short)


# ---------- asset type ----------

_NOTE_WORDS = re.compile(r"\b(ETNs?|Exchange[- ]Traded Notes?)\b")
# The lists shorten some of these ("Pfd"). "Bonds" only in the plural: a "Municipal Bond Fund"
# is not a bond.
_OTHER_WORDS = re.compile(
    r"\b(Warrants?|Rights?|Units?|Preferred|Preference|Pfd|Notes?|Debentures?|Bonds)\b", re.IGNORECASE)

# "Preferred Bank - Common Stock" and "Unit Corporation Common Stock" are plain stocks whose
# company name happens to contain one of the words above. But "Units, each consisting of one
# share of Common Stock" also ends that way, so the second pattern rules such names out.
_ENDS_COMMON = re.compile(r"\b(?:Common (?:Stock|Shares?)|Ordinary Shares?)$", re.IGNORECASE)
_OTHER_PHRASE = re.compile(
    r"\b(?:Preferred|Preference|Pfd) (?:Stock|Shares?)\b|\b(?:Warrants?|Rights?|Units?)\b.*"
    r"\b(?:each|purchase|receive|exercisable|convert\w*|consisting)\b", re.IGNORECASE)


def classify_asset(name: str, is_etf: bool | None, symbol: str = "") -> tuple[str, str, str | None]:
    """(type, basis, matched word). Type is stock, etf, other or unknown.

    The ETF flag of the Nasdaq Trader files decides ETF. A name that says it is a note,
    warrant, right, unit or preferred share is 'other': a plain "stock" would be wrong.
    """
    m = _NOTE_WORDS.search(name)
    if m:
        return "other", "name_word", m.group(1)
    if is_etf is None:
        return "unknown", "source_has_no_type", None
    if is_etf:
        return "etf", "etf_flag", None
    m = _OTHER_WORDS.search(name)
    if m and _ENDS_COMMON.search(name) and not _OTHER_PHRASE.search(name):
        return "stock", "common_wording", None
    if m:
        return "other", "name_word", m.group(1)
    if "$" in symbol:  # Nasdaq Trader's mark for a preferred series or a listed note
        return "other", "symbol_suffix", "$"
    return "stock", "etf_flag_n", None


# ---------- leveraged and inverse, by name ----------

# "Short" is NOT inverse in "Short-Term Treasury" or "Short Duration".
_SHORT = r"\bShort\b(?![- ](?:Term|Duration|Maturity))"
# Issuer naming tables, most specific first. ProShares names often carry no "3x" at all
# (TQQQ is just "UltraPro QQQ"), which is why a generic "3x" pattern is not enough.
_PROSHARES = (
    (re.compile(r"\bUltraPro Short\b"), -3),
    (re.compile(r"\bUltraPro\b"), 3),
    (re.compile(r"\bUltraShort\b"), -2),
    (re.compile(r"\bUltra\b"), 2),
    (re.compile(_SHORT), -1),
)
_PROSHARES_VIX = (re.compile(r"\bUltra\b"), re.compile(_SHORT))  # multiples differ: not claimed
# The Nasdaq list writes some multiply signs as "?": "MicroSectors -3? Short ...".
_GENERIC_X = re.compile(r"(?<![\w.])(?:(?:Bull|Bear)\s+)?-?\d+(?:\.\d+)?(?:\s?[xX]\b|[?\u00d7](?=\s))")
# "Short" alone proves nothing: in the real list it is mostly short-dated bond funds ("Ultra
# Short Income"), sometimes an inverse fund. The card says so instead of choosing.
_UNCLEAR_SHORT = re.compile(rf"{_SHORT}|\bUltraShort\b", re.IGNORECASE)
_NEGATIVE_WORD = re.compile(rf"\b(?:Inverse|Bear)\b|{_SHORT}", re.IGNORECASE)
_ISSUERS = ("ProShares", "Direxion")


def _issuer_in(name: str) -> str | None:
    if re.search(r"\bUltraPro\b", name):  # a ProShares brand; "UltraPro Short Dow30" omits the issuer
        return "ProShares"
    return next((i for i in _ISSUERS if re.search(rf"\b{i}\b", name)), None)


def _lev(multiple, matched, issuer, *, leveraged=None, inverse=None, unclear=False):
    if multiple is not None:
        multiple = int(multiple) if float(multiple).is_integer() else multiple
        leveraged, inverse = abs(multiple) > 1, multiple < 0
    return {"leveraged": bool(leveraged), "inverse": bool(inverse), "multiple": multiple,
            "matched": matched, "issuer": issuer, "unclear": unclear}


def detect_leverage(name: str, is_fund: bool) -> dict | None:
    """Leverage / inverse facts read from a fund's NAME, or None when no rule matches.

    Only funds and notes are scanned: a stock named "Triple 3X Holdings" is not a fund.
    """
    if not is_fund:
        return None
    issuer = _issuer_in(name)
    if issuer == "ProShares":
        if re.search(r"\bVIX\b", name):
            ultra, short = _PROSHARES_VIX
            if m := ultra.search(name):
                return _lev(None, m.group(0), issuer, leveraged=True)
            if m := short.search(name):
                return _lev(None, m.group(0), issuer, inverse=True)
        else:
            for pattern, multiple in _PROSHARES:
                if m := pattern.search(name):
                    return _lev(multiple, m.group(0), issuer)
    if m := _GENERIC_X.search(name):
        value = float(re.search(r"\d+(?:\.\d+)?", m.group(0)).group(0))
        negative = m.group(0).lstrip().startswith("-") or bool(_NEGATIVE_WORD.search(name))
        multiple = -value if negative else value
        return _lev(multiple, m.group(0), issuer) if abs(multiple) != 1 or negative else None
    if m := re.search(r"\b(?:Inverse|Bear)\b", name):
        return _lev(None, m.group(0), issuer, inverse=True)
    if m := re.search(r"\bLeveraged\b", name):
        return _lev(None, m.group(0), issuer, leveraged=True)
    if m := _UNCLEAR_SHORT.search(name):
        return _lev(None, m.group(0), issuer, unclear=True)
    return None


# ---------- issuer of a fund (the founder's VHT case) ----------

_TWO_WORD_ISSUERS = {"first trust", "global x", "state street", "goldman sachs", "morgan stanley",
                     "american century", "john hancock", "bny mellon", "charles schwab"}


def issuer_of(name: str) -> str | None:
    """The fund family: first word of the fund name ('Vanguard'), or two words for a few
    known two-word issuers ('First Trust'). A plain naming convention, not a database."""
    words = name_words(name)
    if words and words[0].lower() == "the":
        words = words[1:]
    if not words:
        return None
    if len(words) > 1 and f"{words[0]} {words[1]}".lower() in _TWO_WORD_ISSUERS:
        return f"{words[0]} {words[1]}"
    return words[0]


# ---------- the card ----------

def _row(s: Security) -> dict:
    return {"symbol": s.symbol, "name": s.name, "exchange": s.exchange,
            "asset_type": classify_asset(s.name, s.is_etf, s.symbol)[0]}


def _same_company(index: RefIndex, q: str, sec: Security | None) -> list[dict]:
    """Other tickers of the same company: same SEC CIK first, else the same cleaned name."""
    if sec is None or sec.is_test:
        return []
    found: dict[str, str] = {}
    if sec.cik is not None:
        for o in index.by_cik.get(sec.cik, []):
            if o.symbol != q:
                found[o.symbol] = "sec_cik"
    if not sec.is_etf:
        core = core_name(sec.name)
        for o in index.by_core_name.get(core, []) if core else []:
            different_cik = None not in (sec.cik, o.cik) and sec.cik != o.cik
            if o.symbol != q and o.symbol not in found and not different_cik:
                found[o.symbol] = "company_name"
    return [{**_row(index.by_symbol[sym]), "basis": basis} for sym, basis in sorted(found.items())]


def _similar(index: RefIndex, q: str, sec: Security | None) -> list[dict]:
    hits: dict[str, list[dict]] = {}

    def add(symbol: str, rule: str, **params) -> None:
        rules = hits.setdefault(symbol, [])
        if not any(r["id"] == rule for r in rules):
            rules.append({"id": rule, "params": params})

    q_fund = bool(sec and sec.is_etf)
    q_issuer = issuer_of(sec.name) if q_fund else None
    for o in index.securities:
        s = o.symbol
        if s == q or o.is_test:
            continue
        kind = edit_kind(q, s)
        if kind == "substitution":
            add(s, "one_letter_different")
        elif kind == "swap":
            add(s, "two_letters_swapped")
        if len(q) >= 2 and len(s) >= 2:
            gap = len(s) - len(q)
            if 0 < gap <= 2 and is_subsequence(q, s):
                add(s, "contained_in")
            elif 0 < -gap <= 2 and is_subsequence(s, q):
                add(s, "contains")
        if kind and q_issuer and o.is_etf and (issuer_of(o.name) or "").lower() == q_issuer.lower():
            add(s, "same_issuer_family", issuer=q_issuer)
    for o in index.by_first_word.get(q, []):  # ZOOM: the first word of "Zoom Communications"
        if o.symbol != q:
            add(o.symbol, "first_word_of_name", word=first_word(o.name))
    word = first_word(sec.name) if sec else None
    other = index.get(word.upper()) if word else None
    if other and other.symbol != q and not other.is_test:
        add(other.symbol, "first_word_of_your_name", word=word)
    if len(q) >= 3:
        for o in index.by_caps_token.get(q, []):  # QQQ in "ProShares UltraPro QQQ"
            if o.symbol != q:
                add(o.symbol, "fund_name_contains", word=q)
    if q_fund:
        for tok in sorted(all_caps_tokens(sec.name)):
            o = index.get(tok)
            if o and o.symbol != q and not o.is_test:
                add(o.symbol, "name_contains_ticker", word=tok)
    return [{**_row(index.by_symbol[s]), "rules": hits[s]} for s in sorted(hits)]


def build_card(index: RefIndex, raw_symbol: str, notes: list[str] | tuple[str, ...] = ()) -> dict:
    """The full card for one ticker. Raises ValueError for text that cannot be a ticker."""
    q = normalize_symbol(raw_symbol)
    if not _SYMBOL.match(q):
        raise ValueError("not a ticker symbol")
    sec = index.get(q)
    if sec:
        q = sec.symbol  # typed the SEC way (BAC-PL): show the symbol as the list writes it
    same = _same_company(index, q, sec)
    card = {
        "symbol": q, "found": sec is not None,
        "name": sec.name if sec else None, "exchange": sec.exchange if sec else None,
        "asset_type": None, "test_issue": bool(sec and sec.is_test), "leverage": None,
        "leverage_checked": False,
        "share_class": share_class(sec.name) if sec else None,
        "same_company": same,
        "similar": _similar(index, q, sec),
        "sources": list(index.sources), "notes": list(notes), "demo": index.demo,
    }
    if sec:
        kind, basis, matched = classify_asset(sec.name, sec.is_etf, sec.symbol)
        card["asset_type"] = {"type": kind, "basis": basis, "matched": matched}
        # Notes (ETNs) are scanned like funds even though their ETF flag is N.
        is_fund = bool(sec.is_etf) or bool(_NOTE_WORDS.search(sec.name))
        card["leverage"] = detect_leverage(sec.name, is_fund)
        # An SEC-only row has no fund flag, so its name was never scanned: say that.
        card["leverage_checked"] = is_fund or sec.is_etf is not None
    return card

