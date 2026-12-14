"""Words that must never appear in anything the user reads (plan section 4d).

Product rule: Rulemark states facts and shows the calculation; it never tells
anyone what to do. Wording that sounds like a recommendation could move the
product into licensed investment-advice territory, so the check runs over every
UI string, in both languages (tests/test_ui_text.py), and will run over every
insight template once the insight engine exists.

The list is kept together with the legal-regulatory agent and still has to be
reviewed by a lawyer (plan 4d). Hebrew inflections beyond the plan's list are
marked below.
"""
import re

BANNED_EN = (
    "buy", "sell", "should", "recommend", "opportunity", "entry", "exit", "target",
    "bullish", "bearish", "oversold", "overbought", "strong", "weak",
)
BANNED_HE = (
    "קנה", "קנייה", "מכור", "מכירה", "כדאי", "מומלץ", "המלצה", "הזדמנות", "כניסה",
    "יציאה", "יעד", "סטופ", "חזק", "חלש", "קנוי יתר", "מכור יתר",
    # additions (inflections of the same ideas), not in the plan's list:
    "לקנות", "למכור", "ממליץ", "להמליץ",
)

# English: whole words, optionally with a plural / -ing / -er ending ("sells", "buyer").
_EN_ALT = "|".join(BANNED_EN)
_EN = re.compile(rf"\b(?:{_EN_ALT})(?:s|es|ing|er|ers)?\b", re.IGNORECASE)
# Hebrew: the word, optionally with a one-or-two-letter prefix (ה, ל, ב, ...) and a short
# ending, not in the middle of a longer word.
_HE_ALT = "|".join(BANNED_HE)
_HE = re.compile(rf"(?<![א-ת])[והבכלמש]{{0,2}}(?:{_HE_ALT})[א-ת]{{0,2}}(?![א-ת])")


def find_banned(text: str) -> list[str]:
    """The banned words found in `text` (empty list = clean)."""
    return [m.group(0) for m in _EN.finditer(text)] + [m.group(0) for m in _HE.finditer(text)]
