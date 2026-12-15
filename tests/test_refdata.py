"""W7 ticker ID card: parsing the reference files, classifying names, similar tickers.

Fixtures are small hand-made excerpts in the real formats (tests/refdata_fixtures.py).
"""
import re
from datetime import date

import pytest
import refdata_fixtures as fx

from rulemark.refcard import build_card, classify_asset, detect_leverage, edit_kind
from rulemark.refdata import (
    RefDataFormatError,
    RefIndex,
    parse_nasdaqlisted,
    parse_otherlisted,
    parse_sec_tickers,
)


@pytest.fixture(scope="module")
def index():
    return RefIndex.build(
        nasdaq=parse_nasdaqlisted(fx.NASDAQ), other=parse_otherlisted(fx.OTHER),
        sec=parse_sec_tickers(fx.SEC), sec_as_of=date(2026, 12, 14),
    )


@pytest.fixture(scope="module")
def nasdaq_only():
    return RefIndex.build(nasdaq=parse_nasdaqlisted(fx.NASDAQ), other=parse_otherlisted(fx.OTHER))


def hit(card, symbol):
    return next((h for h in card["similar"] if h["symbol"] == symbol), None)


def rule_ids(h):
    return [r["id"] for r in h["rules"]]


# ---------- parsing ----------

def test_nasdaq_file_parses_with_etf_flag_test_issue_and_as_of_date():
    parsed = parse_nasdaqlisted(fx.NASDAQ)
    by = {s.symbol: s for s in parsed.securities}
    assert parsed.as_of == date(2026, 12, 14)  # "File Creation Time: 1214202611:01" = MMDDYYYYHH:MM
    assert "File Creation Time" not in " ".join(by)  # the footer is not a security
    assert by["TQQQ"].is_etf is True and by["ZM"].is_etf is False
    assert by["ZM"].name == "Zoom Communications, Inc. - Class A Common Stock"
    assert by["ZM"].exchange == "Nasdaq" and by["ZVZZT"].is_test is True


def test_other_file_parses_exchange_codes_and_keeps_dotted_symbols():
    by = {s.symbol: s for s in parse_otherlisted(fx.OTHER).securities}
    assert by["VHT"].exchange == "NYSE Arca" and by["VHT"].is_etf is True
    assert by["BRK.B"].exchange == "NYSE" and by["VHC"].exchange == "NYSE American"
    assert by["UVXY"].exchange == "Cboe BZX"
    assert by["ZZZTX"].is_test is True


def test_sec_file_gives_ciks_and_normalises_dashes():
    entries = parse_sec_tickers(fx.SEC)
    assert {e.ticker for e in entries if e.cik == 1652044} == {"GOOG", "GOOGL"}
    assert "BRK.B" in {e.ticker for e in entries}  # SEC writes BRK-B, Nasdaq writes BRK.B


@pytest.mark.parametrize("parse, text", [
    (parse_nasdaqlisted, "Name|Other\nA|B\n"),
    (parse_otherlisted, ""),
    (parse_sec_tickers, "not json"),
    (parse_sec_tickers, '{"0": {"ticker": "ZM"}}'),
])
def test_wrong_format_is_refused_not_guessed(parse, text):
    with pytest.raises(RefDataFormatError):
        parse(text)


def test_merge_adds_sec_cik_and_sec_only_names(index):
    assert index.get("ZM").cik == 1585521
    zoom = index.get("ZOOM")  # only in the SEC file
    assert zoom.exchange is None and zoom.is_etf is None and zoom.cik == 9990001


# ---------- asset type ----------

@pytest.mark.parametrize("name, is_etf, expected, matched", [
    ("Vanguard Health Care ETF", True, "etf", None),
    ("Zoom Communications, Inc. - Class A Common Stock", False, "stock", None),
    ("Apple Inc. Warrants", False, "other", "Warrants"),
    ("Acme Corp. - Subordinated Notes due 2030", False, "other", "Notes"),
    ("MicroSectors FANG+ Index 3X Leveraged ETN", False, "other", "ETN"),
    ("Big Co 6.5% Series B Cumulative Preferred Stock", False, "other", "Preferred"),
])
def test_asset_type(name, is_etf, expected, matched):
    kind, _basis, word = classify_asset(name, is_etf)
    assert kind == expected and word == matched


# ---------- leveraged / inverse by NAME rules per issuer ----------

@pytest.mark.parametrize("name, multiple, matched", [
    ("ProShares UltraPro QQQ", 3, "UltraPro"),                      # TQQQ: no "3x" in the name!
    ("ProShares UltraPro Short QQQ", -3, "UltraPro Short"),         # SQQQ
    ("ProShares Ultra QQQ", 2, "Ultra"),
    ("ProShares UltraShort S&P500", -2, "UltraShort"),
    ("ProShares UltraPro Short S&P500", -3, "UltraPro Short"),
    ("ProShares Short S&P500", -1, "Short"),
    ("Direxion Daily Semiconductor Bull 3X Shares", 3, "Bull 3X"),
    ("Direxion Daily Semiconductor Bear 3X Shares", -3, "Bear 3X"),
    ("Corgi BRKB 2x Daily ETF", 2, "2x"),
    ("Some Fund -1x Daily Inverse ETF", -1, "-1x"),
])
def test_leverage_known_names(name, multiple, matched):
    lev = detect_leverage(name, is_fund=True)
    assert lev is not None and lev["multiple"] == multiple and lev["matched"] == matched
    assert lev["inverse"] is (multiple < 0) and lev["leveraged"] is (abs(multiple) > 1)


def test_tqqq_wrong_way_vs_right_way():
    """The generic '3x' pattern alone MISSES TQQQ (the name has no 3x); the issuer table finds it."""
    name = "ProShares UltraPro QQQ"
    naive = re.search(r"-?\d(?:\.\d+)?\s?[xX]\b", name)
    assert naive is None  # wrong way: would say "no leverage"
    assert detect_leverage(name, is_fund=True)["multiple"] == 3  # right way


def test_short_term_is_not_inverse_wrong_way_vs_right_way():
    """Substring 'Short' would flag these as inverse; the rules must not."""
    traps = ["Vanguard Short-Term Treasury ETF", "iShares Ultra Short-Term Bond ETF",
             "SPDR Nuveen Short Term Municipal Bond ETF", "PIMCO Short Duration ETF"]
    assert all("short" in t.lower() for t in traps)  # wrong way: naive substring flags all four
    assert [detect_leverage(t, is_fund=True) for t in traps] == [None] * 4  # right way


def test_vix_products_are_flagged_without_inventing_a_multiple():
    lev = detect_leverage("ProShares Ultra VIX Short-Term Futures ETF", is_fund=True)
    assert lev["leveraged"] is True and lev["multiple"] is None  # issuer-specific, not claimed


def test_plain_funds_and_non_funds_are_not_flagged():
    assert detect_leverage("Invesco QQQ Trust, Series 1", is_fund=True) is None
    assert detect_leverage("Triple 3X Holdings Corp Common Stock", is_fund=False) is None  # stocks are not scanned


def test_etn_names_are_scanned_even_though_the_etf_flag_is_n(index):
    card = build_card(index, "BULZ")
    assert card["asset_type"]["type"] == "other" and card["leverage"]["multiple"] == 3


def test_no_match_never_says_not_leveraged(index):
    card = build_card(index, "QQQ")
    assert card["leverage"] is None  # the UI wording for None is "not identified from the name"


# ---------- edit distance ----------

@pytest.mark.parametrize("a, b, kind", [
    ("VHT", "VGT", "substitution"), ("AB", "BA", "swap"), ("ZM", "ZMX", "insertion"),
    ("ZMX", "ZM", "deletion"), ("VHT", "VOO", None), ("VHT", "VHT", None), ("AB", "CD", None),
])
def test_edit_kind(a, b, kind):
    assert edit_kind(a, b) == kind


# ---------- the card ----------

def test_card_for_vht_shows_same_issuer_near_tickers_with_full_names(index):
    card = build_card(index, "vht")
    assert card["symbol"] == "VHT" and card["found"] is True
    assert card["name"] == "Vanguard Health Care ETF" and card["exchange"] == "NYSE Arca"
    assert card["asset_type"]["type"] == "etf" and card["leverage"] is None
    vgt = hit(card, "VGT")
    assert vgt["name"] == "Vanguard Information Tech ETF"  # the focus difference is visible
    assert "one_letter_different" in rule_ids(vgt) and "same_issuer_family" in rule_ids(vgt)
    assert {"id": "same_issuer_family", "params": {"issuer": "Vanguard"}} in vgt["rules"]
    assert "same_issuer_family" in rule_ids(hit(card, "VOT"))
    assert hit(card, "VOO") is None  # two letters different, not a near ticker


def test_same_issuer_rule_wrong_way_vs_right_way(index):
    """Wrong way: every ticker one edit from VHT. Right way: the family rule only marks Vanguard funds."""
    card = build_card(index, "VHT")
    one_edit = {s.symbol for s in index.securities if edit_kind("VHT", s.symbol)}
    assert {"VGT", "VOT", "VHC", "VHF"} <= one_edit            # wrong way: VHC (a stock) and VHF (another issuer) included
    family = {h["symbol"] for h in card["similar"] if "same_issuer_family" in rule_ids(h)}
    assert family == {"VGT", "VOT"}                             # right way: same issuer only
    assert "same_issuer_family" not in rule_ids(hit(card, "VHC"))


def test_zm_and_zoom_are_linked_by_contained_in_and_the_company_name(index):
    # The user types ZM: ZM is contained in ZOOM, and ZOOM is the first word of ZM's name.
    zoom_hit = hit(build_card(index, "ZM"), "ZOOM")
    assert {"contained_in", "first_word_of_your_name"} <= set(rule_ids(zoom_hit))
    # The user types ZOOM: ZM is contained in ZOOM, and ZOOM is the first word of ZM's name.
    zm_hit = hit(build_card(index, "ZOOM"), "ZM")
    assert {"contains", "first_word_of_name"} <= set(rule_ids(zm_hit))
    assert {"id": "first_word_of_name", "params": {"word": "Zoom"}} in zm_hit["rules"]


def test_zoom_typed_alone_still_finds_zm_when_zoom_is_not_in_any_list(nasdaq_only):
    card = build_card(nasdaq_only, "ZOOM")
    assert card["found"] is False and card["name"] is None
    assert {"contains", "first_word_of_name"} <= set(rule_ids(hit(card, "ZM")))


def test_one_letter_typo_finds_the_real_ticker(index):
    card = build_card(index, "AAPK")
    assert card["found"] is False
    assert "one_letter_different" in rule_ids(hit(card, "AAPL"))


def test_swapped_letters_and_extra_letter(index):
    assert "two_letters_swapped" in rule_ids(hit(build_card(index, "HVT"), "VHT"))
    card = build_card(index, "AAPL")
    assert "contained_in" in rule_ids(hit(card, "AAPLW")) and card["asset_type"]["type"] == "stock"
    assert "contains" in rule_ids(hit(build_card(index, "AAPLW"), "AAPL"))


def test_fund_name_containing_the_ticker_links_qqq_with_its_leveraged_funds(index):
    qqq = build_card(index, "QQQ")
    assert "fund_name_contains" in rule_ids(hit(qqq, "TQQQ"))
    assert "fund_name_contains" in rule_ids(hit(qqq, "SQQQ"))
    assert "contained_in" in rule_ids(hit(qqq, "TQQQ"))
    tqqq = build_card(index, "TQQQ")
    assert "name_contains_ticker" in rule_ids(hit(tqqq, "QQQ"))


def test_tqqq_and_sqqq_cards(index):
    tqqq, sqqq = build_card(index, "TQQQ"), build_card(index, "SQQQ")
    assert tqqq["leverage"] == {"leveraged": True, "inverse": False, "multiple": 3,
                                "matched": "UltraPro", "issuer": "ProShares", "unclear": False}
    assert sqqq["leverage"]["inverse"] is True and sqqq["leverage"]["multiple"] == -3
    assert sqqq["leverage"]["matched"] == "UltraPro Short"
    assert tqqq["asset_type"] == {"type": "etf", "basis": "etf_flag", "matched": None}


def test_share_classes_and_other_tickers_of_the_same_company(index, nasdaq_only):
    goog = build_card(index, "GOOG")
    assert goog["share_class"] == "Class C"
    assert [c["symbol"] for c in goog["same_company"]] == ["GOOGL"]
    assert goog["same_company"][0]["basis"] == "sec_cik"
    # a share class is also a spelling neighbour, so it may appear in both sections
    assert rule_ids(hit(goog, "GOOGL")) == ["contained_in"]
    # Nasdaq files alone (no CIK): the cleaned company name still groups BRK.A / BRK.B
    brk = build_card(nasdaq_only, "BRK.A")
    assert [(c["symbol"], c["basis"]) for c in brk["same_company"]] == [("BRK.B", "company_name")]


def test_test_issues_are_never_listed_as_similar_tickers(index):
    assert hit(build_card(index, "ZVZZ"), "ZVZZT") is None
    assert build_card(index, "ZVZZT")["test_issue"] is True


def test_similar_list_is_alphabetical_unranked_and_each_row_says_why(index):
    card = build_card(index, "VHT")
    symbols = [h["symbol"] for h in card["similar"]]
    assert symbols == sorted(symbols) and len(symbols) >= 3
    assert all(h["rules"] and h["name"] for h in card["similar"])
    # Nothing that could rank, highlight or pre-select: the exact shape of a row.
    assert set(card["similar"][0]) == {"symbol", "name", "exchange", "asset_type", "rules"}
    assert set(card) == {"symbol", "found", "name", "exchange", "asset_type", "test_issue", "leverage",
                         "leverage_checked",
                         "share_class", "same_company", "similar", "sources", "notes", "demo"}


def test_card_has_sources_with_as_of_dates(index, nasdaq_only):
    card = build_card(index, "ZM")
    assert card["sources"] == [{"id": "nasdaq_trader", "as_of": "2026-12-14"},
                               {"id": "sec_company_tickers", "as_of": "2026-12-14"}]
    assert [s["id"] for s in build_card(nasdaq_only, "ZM")["sources"]] == ["nasdaq_trader"]


@pytest.mark.parametrize("bad", ["", "   ", "A B", "<script>", "WAYTOOLONGSYMBOL1", "../x"])
def test_invalid_symbols_are_rejected(index, bad):
    with pytest.raises(ValueError):
        build_card(index, bad)
