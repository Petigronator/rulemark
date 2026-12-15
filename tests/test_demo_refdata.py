"""The fictional reference file: same parser as the real files, nothing real inside."""
import pytest

from rulemark import demo_refdata
from rulemark.demo import DEMO_NAMES, DEMO_SYMBOLS
from rulemark.refcard import build_card
from rulemark.refdata import parse_nasdaqlisted, parse_otherlisted, parse_sec_tickers
from rulemark.refdata_fetch import default_cache_dir

# Symbols that exist only in the reference file, besides the watchlist: look-alikes and a
# fictional fund family. Listed explicitly so a new row cannot slip in unnoticed.
EXTRA = {"ARVU", "BLXT", "CRYN.B", "DLMRW", "KDX", "KDXL", "KDXS", "KGT", "KHT", "KOT"}


@pytest.fixture(scope="module")
def index():
    return demo_refdata.demo_index()


def hit(card, symbol):
    return next((h for h in card["similar"] if h["symbol"] == symbol), None)


def test_the_demo_file_goes_through_the_real_parsers():
    for text, parse in ((demo_refdata.NASDAQ_LISTED, parse_nasdaqlisted),
                        (demo_refdata.OTHER_LISTED, parse_otherlisted)):
        assert parse(text).securities and parse(text).as_of is not None
    assert parse_sec_tickers(demo_refdata.SEC_COMPANY_TICKERS)


def test_only_the_watchlist_and_the_listed_fictional_extras_are_in_the_file(index):
    assert {s.symbol for s in index.securities} == set(DEMO_SYMBOLS) | EXTRA


def test_every_name_says_fictional(index):
    assert all(s.name.endswith("(fictional)") for s in index.securities)
    assert index.demo is True and index.sources == [{"id": "demo_reference", "as_of": "2026-01-05"}]


def test_watchlist_names_match_the_demo_market(index):
    for symbol, name in DEMO_NAMES.items():
        assert index.get(symbol).name.startswith(name)


def test_no_famous_real_ticker_or_real_issuer_is_in_the_file(index):
    real = {"AAPL", "MSFT", "ZM", "ZOOM", "TQQQ", "SQQQ", "QQQ", "VHT", "VGT", "SPY", "TSLA", "GOOG"}
    assert not real & {s.symbol for s in index.securities}
    text = " ".join(s.name for s in index.securities).lower()
    assert not any(w in text for w in ("vanguard", "proshares", "direxion", "ishares", "invesco"))


# Found on 2026-12-15 with the real Nasdaq Trader list: the demo benchmark index "DMX" (from
# the first demo, before W7) is also a real ETF ticker. Every OTHER demo symbol is unused.
# Renaming the index touches the whole demo market, so it is the COO's / Roy's call.
KNOWN_REAL_COLLISIONS = {"DMX"}


def test_no_new_demo_symbol_exists_in_a_real_list_on_this_pc(index):
    """Local only: skipped when the real lists have not been downloaded on this machine."""
    cache = default_cache_dir()
    files = [cache / "nasdaqlisted.txt", cache / "otherlisted.txt"]
    if not all(f.is_file() for f in files):
        pytest.skip("real reference files are not on this PC")
    real = {s.symbol for s in parse_nasdaqlisted(files[0].read_text(encoding="utf-8")).securities}
    real |= {s.symbol for s in parse_otherlisted(files[1].read_text(encoding="utf-8")).securities}
    assert real & {s.symbol for s in index.securities} == KNOWN_REAL_COLLISIONS


def test_every_kind_of_card_can_be_shown_in_the_demo(index):
    arvo = build_card(index, "ARVO")
    assert "one_letter_different" in [r["id"] for r in hit(arvo, "ARVU")["rules"]]
    assert "two_letters_swapped" in [r["id"] for r in hit(build_card(index, "BLTX"), "BLXT")["rules"]]
    dlmr = build_card(index, "DLMR")
    assert "contained_in" in [r["id"] for r in hit(dlmr, "DLMRW")["rules"]]
    assert build_card(index, "DLMRW")["asset_type"]["type"] == "other"
    fjord = build_card(index, "FJORD")  # the ZOOM / ZM pattern, invented
    assert fjord["found"] is False
    assert {"contains", "first_word_of_name"} <= {r["id"] for r in hit(fjord, "FJRD")["rules"]}
    cryn = build_card(index, "CRYN")
    assert [c["symbol"] for c in cryn["same_company"]] == ["CRYN.B"] and cryn["share_class"] == "Class A"
    kht = build_card(index, "KHT")  # the VHT / VGT pattern, invented
    assert {"KGT", "KOT"} <= {h["symbol"] for h in kht["similar"] if
                              "same_issuer_family" in [r["id"] for r in h["rules"]]}
    assert build_card(index, "KDXL")["leverage"]["multiple"] == 3
    kdxs = build_card(index, "KDXS")["leverage"]
    assert kdxs["multiple"] == -3 and kdxs["inverse"] is True
    assert hit(build_card(index, "DMX"), "KDXL") is not None  # fund names that contain DMX
    assert build_card(index, "ARVO")["found"] and build_card(index, "ARVO")["leverage"] is None
