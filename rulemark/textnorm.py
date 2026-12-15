"""Small text helpers for company and fund names (used only by the ticker ID card)."""
import re

_WORD = re.compile(r"[A-Za-z0-9]+")
# Where the company's name ends and the description of the security starts, e.g.
# "Berkshire Hathaway Inc.| New Common Stock". Only this tail is cut off. Words inside the
# name are kept: dropping "American" or "Capital" anywhere made unrelated companies equal.
_DESCRIPTION = re.compile(
    r"\s(?:\(New\)\s+|New\s+)?(?:"
    r"Class\s+[A-Z0-9]{1,2}\b|Series\s+[A-Z0-9]{1,2}\b|Common\s+(?:Stock|Shares?|Units?)\b|"
    r"Ordinary\s+Shares?\b|Capital\s+Stock\b|(?:American\s+)?Depositary\s+(?:Shares?|Receipts?)\b|"
    r"Preferred\s+(?:Stock|Shares?)\b|(?:Redeemable\s+)?(?:Warrants?|Rights?|Units?)\b|"
    r"(?:Non-?)?Voting\b|Subordinate\b|AD[RS]s?\b)", re.IGNORECASE)
# Capitalised words that are not tickers even though they are all capitals.
_CAPS_STOP = {"ETF", "ETN", "USD", "USA", "THE", "FUND", "LLC", "INC", "CORP", "LTD", "NAV"}


def name_words(name: str) -> list[str]:
    return _WORD.findall(name.split(" - ")[0])


def core_name(name: str) -> str:
    """The company name without the description of the security, in lower case."""
    name = name.split(" - ")[0]
    m = _DESCRIPTION.search(name)
    return " ".join(w.lower() for w in name_words(name[:m.start()] if m else name) if w.lower() != "the")


def first_word(name: str) -> str | None:
    """First meaningful word of a company name ('Zoom' for 'Zoom Communications, Inc.')."""
    for w in name_words(name):
        if w.lower() not in {"the"}:
            return w if len(w) >= 3 else None
    return None


def all_caps_tokens(name: str) -> set[str]:
    """ALL-CAPS words of 3-5 letters, e.g. QQQ in 'ProShares UltraPro QQQ'. Words such as
    'Gold' are not tickers in a fund name, so only the capitalised form counts."""
    return {w for w in _WORD.findall(name) if w.isupper() and w.isalpha() and 3 <= len(w) <= 5
            and w not in _CAPS_STOP}


_CLASS = re.compile(r"\bClass\s+([A-Z0-9]{1,2})\b")


def share_class(name: str) -> str | None:
    """'Class A' from the name, if the name states one."""
    m = _CLASS.search(name)
    return f"Class {m.group(1)}" if m else None
