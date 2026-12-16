"""Every word the user can read is checked against the banned-word list (plan 4d).

Covers: both languages of i18n.json, the HTML, the manifest, string literals in
app.js, and the text the server itself sends (fictional company names, the app
title, labels in API responses). Also checks that both languages are complete and
that every number shown in "how is this calculated?" has a label.
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rulemark.app import create_app
from rulemark.banned_words import find_banned
from rulemark.config import Settings
from rulemark.demo import DEMO_NAMES, DemoProvider

STATIC = Path(__file__).parent.parent / "rulemark" / "static"
DICT = json.loads((STATIC / "i18n.json").read_text(encoding="utf-8"))


# ---------- the checker itself ----------

@pytest.mark.parametrize("text", [
    "Buy now", "You should sell", "A great opportunity", "Bullish and strong", "Weak hands",
    "Exit target reached", "overbought", "The entry point", "Sells at open",
    "כדאי לקנות", "מומלץ", "זו הזדמנות", "ההמלצה שלנו", "כניסה לפוזיציה", "מניה חזקה",
])
def test_the_checker_catches_recommendation_wording(text):
    assert find_banned(text), text


@pytest.mark.parametrize("text", [
    "Volatility 30d, annualised", "Information only. Not investment advice.",
    "Largest intraday drawdown today", "בטא מול DMKX", "מידע בלבד. אין בכך ייעוץ השקעות.",
    "תנודתיות 30 ימים, שנתית", "Boltix Energy", "Trades today",
])
def test_the_checker_leaves_plain_facts_alone(text):
    assert find_banned(text) == []


# ---------- the shipped text ----------

def test_both_languages_have_exactly_the_same_keys():
    assert set(DICT["en"]) == set(DICT["he"])
    assert all(isinstance(v, str) and v.strip() for lang in DICT.values() for v in lang.values())


def test_no_banned_word_in_any_ui_string_in_either_language():
    found = {(lang, key): find_banned(text)
             for lang, strings in DICT.items() for key, text in strings.items()
             if find_banned(text)}
    assert not found, found


def _visible_html_text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.DOTALL)
    attrs = " ".join(re.findall(r'(?:title|alt|aria-label|content)="([^"]*)"', html))
    return re.sub(r"<[^>]+>", " ", html) + " " + attrs


def test_no_banned_word_in_the_html_or_manifest():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    manifest = json.loads((STATIC / "manifest.json").read_text(encoding="utf-8"))
    assert find_banned(_visible_html_text(html)) == []
    assert find_banned(" ".join([manifest["name"], manifest["short_name"], manifest["description"]])) == []


def _js_string_literals(js: str) -> list[str]:
    js = re.sub(r"/\*.*?\*/", " ", js, flags=re.DOTALL)
    js = re.sub(r"(^|\s)//[^\n]*", " ", js)
    return [m.group(2) for m in re.finditer(r"""(["'`])((?:\\.|(?!\1).)*)\1""", js)]


def test_no_banned_word_in_javascript_string_literals():
    literals = [s for js in ("app.js", "rules.js")
                for s in _js_string_literals((STATIC / js).read_text(encoding="utf-8"))]
    assert len(literals) > 50  # the scanner really found the strings
    assert [s for s in literals if find_banned(s)] == []


def test_server_side_text_is_clean():
    texts = list(DEMO_NAMES.values()) + list(DEMO_NAMES) + [Settings(_env_file=None).app_display_name]
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True)
    texts.append(app.title)
    with TestClient(app) as c:
        body = c.get("/api/symbols").json()
        texts += [body["name"], body["source"]] + [r["name"] for r in body["symbols"]]
        explain = c.get("/api/symbols/ARVO/explain").json()
        texts += list(explain["metrics"]) + [k for v in explain["metrics"].values() for k in v["inputs"]]
    assert [t for t in texts if find_banned(t)] == []


def test_every_calculation_input_and_metric_has_a_label_in_both_languages():
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True)
    with TestClient(app) as c:
        metrics = c.get("/api/symbols/ARVO/explain").json()["metrics"]
    for lang, strings in DICT.items():
        for metric_id, e in metrics.items():
            base = "vol" if metric_id.startswith("vol_") else metric_id
            assert f"metric.{base}" in strings and f"formula.{base}" in strings, (lang, metric_id)
            for key in e["inputs"]:
                assert f"input.{key}" in strings, (lang, key)
    # the "not enough data" path shows these two as well
    assert {"input.available", "input.needed"} <= set(DICT["en"])


def test_the_demo_banner_and_disclaimer_are_present_in_both_languages():
    for lang in ("en", "he"):
        assert DICT[lang]["banner.demo"] and DICT[lang]["footer.disclaimer"]
    assert "DEMO DATA" in DICT["en"]["banner.demo"]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'data-i18n="banner.demo"' in html and 'data-i18n="footer.disclaimer"' in html


def test_the_chart_attribution_logo_stays_on():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "attributionLogo: true" in js
    assert "attributionLogo: false" not in js


# ---------- the ticker ID card (W7) ----------

CARD_KEYS = sorted(k for k in DICT["en"] if k.startswith(("card.", "lookup.")))
# Values for the {placeholders} so the sentences the user really reads are scanned too.
SAMPLE = {"symbol": "ARVO", "word": "Zoom", "matched": "UltraPro Short", "issuer": "ProShares",
          "multiple": "-3", "date": "2026-12-14"}


def _filled(text: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: SAMPLE.get(m.group(1), "x"), text)


def test_card_templates_are_found_and_free_of_banned_words_in_both_languages():
    assert len(CARD_KEYS) > 60  # the scan really covers the card
    bad = {(lang, k): find_banned(_filled(DICT[lang][k])) for lang in DICT for k in CARD_KEYS
           if find_banned(_filled(DICT[lang][k]))}
    assert not bad, bad


def test_the_similar_tickers_title_is_exact():
    assert DICT["en"]["card.similar.title"] == "Similar tickers (for identification only)"
    assert "did you mean" not in " ".join(DICT["en"][k].lower() for k in CARD_KEYS)
    assert "לזיהוי בלבד" in DICT["he"]["card.similar.title"]


def test_every_id_the_card_can_send_has_text_in_both_languages():
    from rulemark.refcard import ASSET_BASES, ASSET_TYPES, RULE_IDS, SAME_COMPANY_BASES
    from rulemark.refdata_fetch import NOTE_IDS
    keys = ([f"card.rule.{i}" for i in RULE_IDS]
            + [f"card.type.{i}" for i in ASSET_TYPES] + [f"card.type.short.{i}" for i in ASSET_TYPES]
            + [f"card.basis.{i}" for i in ASSET_BASES] + [f"card.same.{i}" for i in SAME_COMPANY_BASES]
            + [f"card.note.{i}" for i in NOTE_IDS]
            + [f"card.source.{i}" for i in ("nasdaq_trader", "sec_company_tickers", "demo_reference")])
    for lang in DICT:
        assert [k for k in keys if k not in DICT[lang]] == [], lang


def test_the_ids_in_real_cards_are_all_known_ids():
    """A new rule added in code but not listed (and so not translated) fails here."""
    import refdata_fixtures as fx

    from rulemark.demo_refdata import demo_index
    from rulemark.refcard import ASSET_BASES, ASSET_TYPES, RULE_IDS, build_card
    from rulemark.refdata import (
        RefIndex,
        parse_nasdaqlisted,
        parse_otherlisted,
        parse_sec_tickers,
    )
    real_shape = RefIndex.build(nasdaq=parse_nasdaqlisted(fx.NASDAQ), other=parse_otherlisted(fx.OTHER),
                                sec=parse_sec_tickers(fx.SEC))
    seen_rules, seen_types, seen_bases = set(), set(), set()
    for index in (demo_index(), real_shape):
        for sym in list(index.by_symbol) + ["ZOOM", "FJORD", "AAPK", "HVT"]:
            card = build_card(index, sym)
            for row in card["similar"]:
                seen_rules |= {r["id"] for r in row["rules"]}
                seen_types.add(row["asset_type"])
            if card["asset_type"]:
                seen_types.add(card["asset_type"]["type"])
                seen_bases.add(card["asset_type"]["basis"])
    assert seen_rules <= set(RULE_IDS) and seen_types <= set(ASSET_TYPES) and seen_bases <= set(ASSET_BASES)
    assert seen_rules == set(RULE_IDS)  # and every rule was really exercised


# ---------- the user's own levels and messages (I1) ----------

def test_every_text_the_rules_screen_uses_exists():
    js = (STATIC / "rules.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    used = {k for k in re.findall(r'"(rules\.[a-z_.]+)"', js + html)}
    used |= {"rules.waiting_down", "rules.waiting_up"}
    used |= {f"rules.error.{c}" for c in re.findall(r'RuleError\("(\w+)"\)', (STATIC.parent / "rules.py").read_text(encoding="utf-8"))}
    assert len(used) > 30
    assert used == {k for k in DICT["en"] if k.startswith("rules.")}  # none missing, none unused


def test_the_message_starts_empty_and_nothing_is_suggested():
    """Legal check I1: no script, no default level, synthetic speech is labelled."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    form = html[html.index('id="rule-form"'):html.index("</form>", html.index('id="rule-form"'))]
    assert "placeholder" not in form and "value=" not in form and "<select" not in form
    assert "ynthetic" in DICT["en"]["rules.example_label"] and "ynthetic" in DICT["en"]["rules.read_aloud"]
    assert "מלאכותי" in DICT["he"]["rules.example_label"] and "מלאכותי" in DICT["he"]["rules.read_aloud"]
    js = (STATIC / "rules.js").read_text(encoding="utf-8")
    assert "v.localService" in js  # never a cloud voice
    assert "AI" in DICT["en"]["rules.read_aloud_ai"] and "AI" in DICT["he"]["rules.read_aloud_ai"]
    assert '=== "woman" ? "woman" : "man"' in js  # Roy: the man is the default
    assert "const OWN_VOICE = false;" in js and "rec.hidden = !OWN_VOICE;" in js  # Roy: no own voice for now
