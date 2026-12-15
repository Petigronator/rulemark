"""Manual smoke test of the ticker ID card against the REAL reference lists (needs internet).

Downloads Nasdaq Trader's nasdaqlisted.txt and otherlisted.txt (no key needed) and, only if
SEC_USER_AGENT is set, the SEC's company_tickers.json. Files go to the local cache
(%LOCALAPPDATA%\\Rulemark\\refdata), never into the repo. Prints the cards for VHT, ZM, ZOOM,
TQQQ and SQQQ and checks the known cases; exit code 1 if one is wrong.

Usage: python scripts/refdata_smoke.py [--env-file PATH] [SYMBOL ...]

The .env is read by the settings loader only. This script never prints, logs or copies a
value from it (the SEC User-Agent is your name and email).
"""
import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rulemark.config import Settings
from rulemark.refcard import build_card
from rulemark.refdata_fetch import RefDataLoader, default_cache_dir

EN = json.loads((ROOT / "rulemark" / "static" / "i18n.json").read_text(encoding="utf-8"))["en"]
DEFAULT_SYMBOLS = ["VHT", "ZM", "ZOOM", "TQQQ", "SQQQ"]


def t(key: str, **params) -> str:
    return EN[key].format(**params) if params else EN[key]


def format_card(c: dict) -> str:
    """The card as text, with the same English sentences the web page uses."""
    lines = [f"=== {c['symbol']}" + (f"  {c['name']}" if c["name"] else "")]
    for n in c["notes"]:
        lines.append(f"  note: {t('card.note.' + n)}")
    if not c["found"]:
        lines.append("  " + t("card.not_found", symbol=c["symbol"]))
    else:
        a = c["asset_type"]
        lines += [f"  {t('card.field.exchange')}: {c['exchange'] or t('card.exchange.none')}",
                  f"  {t('card.field.type')}: {t('card.type.' + a['type'])} ({t('card.basis.' + a['basis'], word=a['matched'] or '')})"]
        lev = c["leverage"]
        if lev is None:
            lines.append(f"  {t('card.field.leverage')}: {t('card.lev.none')}")
        else:
            kind = "both" if lev["leveraged"] and lev["inverse"] else "inverse" if lev["inverse"] else "leveraged"
            extra = f", {lev['multiple']}x" if lev["multiple"] is not None else ""
            lines.append(f"  {t('card.field.leverage')}: {t('card.lev.' + kind)}{extra}. "
                         + t("card.lev.reason", matched=lev["matched"]))
        lines.append(f"  {t('card.field.class')}: {c['share_class'] or t('card.class.none')}")
        others = ", ".join(f"{s['symbol']} ({s['name']}; {t('card.same.' + s['basis'])})" for s in c["same_company"])
        lines.append(f"  {t('card.field.same_company')}: {others or t('card.same.none')}")
    lines.append(f"  {t('card.similar.title')}  [{len(c['similar'])}]")
    for s in c["similar"]:
        why = "; ".join(t("card.rule." + r["id"], **{k: v or "" for k, v in r["params"].items()}) for r in s["rules"])
        lines.append(f"    {s['symbol']:<7} {s['name'][:62]:<62} | {why}")
    lines.append("  " + t("card.source") + ": " + "; ".join(
        f"{t('card.source.' + s['id'])}, {t('card.asof', date=s['as_of'])}" for s in c["sources"]))
    return "\n".join(lines)


def check_known_cases(cards: dict[str, dict]) -> list[str]:
    """Known facts about the real lists. A failure means the data or a rule changed."""
    bad = []

    def rules(card, sym):
        return {r["id"] for s in card["similar"] if s["symbol"] == sym for r in s["rules"]}

    if "TQQQ" in cards:
        c = cards["TQQQ"]
        if not (c["found"] and c["asset_type"]["type"] == "etf" and (c["leverage"] or {}).get("multiple") == 3):
            bad.append("TQQQ should be an ETF with leverage 3x")
    if "SQQQ" in cards:
        c = cards["SQQQ"]
        if not (c["found"] and c["asset_type"]["type"] == "etf" and (c["leverage"] or {}).get("multiple") == -3):
            bad.append("SQQQ should be an ETF with leverage -3x")
    if "ZM" in cards and not cards["ZM"]["found"]:
        bad.append("ZM should be in the lists")
    if "ZOOM" in cards and "first_word_of_name" not in rules(cards["ZOOM"], "ZM"):
        bad.append("ZOOM should be linked to ZM by the company-name rule")
    if "VHT" in cards:
        fam = {s["symbol"] for s in cards["VHT"]["similar"] if any(r["id"] == "same_issuer_family" for r in s["rules"])}
        if "VGT" not in fam:
            bad.append("VHT should list VGT as a same-issuer near ticker")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env-file", default=".env", help="path of the .env that holds SEC_USER_AGENT")
    ap.add_argument("symbols", nargs="*", default=DEFAULT_SYMBOLS)
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # the cards contain curly quotes; Windows consoles default to cp1252
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # file names only, no headers
    settings = Settings(_env_file=args.env_file)
    ua = settings.sec_user_agent.get_secret_value() if settings.sec_user_agent else None
    print(f"cache folder: {default_cache_dir()}")
    print(f"SEC: {'on (SEC_USER_AGENT is set)' if ua else 'off (SEC_USER_AGENT is empty), Nasdaq Trader only'}")
    index, notes = RefDataLoader(sec_user_agent=ua).get()
    print(f"{len(index.securities)} securities; sources: {index.sources}; notes: {notes}\n")
    cards = {s.upper(): build_card(index, s, notes) for s in args.symbols}
    for card in cards.values():
        print(format_card(card), "\n")
    problems = check_known_cases(cards)
    print("known cases: " + ("all as expected" if not problems else "PROBLEMS"))
    for p in problems:
        print("  - " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
