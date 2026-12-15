"""Reference data for the ticker ID card (W7): parse the public symbol lists into one index.

Three file formats, one parser each, used for BOTH real files (personal mode) and the
hand-written fictional file (demo and public build, see demo_refdata.py). So what the
demo shows really is the production logic.

  - Nasdaq Trader  nasdaqlisted.txt   pipe-separated, Nasdaq-listed names, ETF flag
  - Nasdaq Trader  otherlisted.txt    pipe-separated, NYSE / NYSE Arca / ... names, ETF flag
  - SEC            company_tickers.json   CIK + ticker + company name (several tickers per CIK)

Nothing here touches the network or the disk: that is refdata_fetch.py.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from rulemark.textnorm import all_caps_tokens, core_name, first_word


class RefDataFormatError(ValueError):
    """A reference file does not look like the format we expect. Never guessed around."""


class RefDataUnavailable(RuntimeError):
    """No Nasdaq list at all: neither downloaded nor cached."""


@dataclass(frozen=True)
class Security:
    symbol: str
    name: str
    exchange: str | None  # None: only in the SEC list, which has no exchange field
    is_etf: bool | None   # None: the source has no such flag (SEC-only rows)
    is_test: bool = False
    cik: int | None = None


@dataclass(frozen=True)
class ParsedList:
    securities: list[Security]
    as_of: date | None


@dataclass(frozen=True)
class SecEntry:
    cik: int
    ticker: str
    title: str


# Market category of nasdaqlisted.txt is only a tier of the one Nasdaq exchange.
NASDAQ_EXCHANGE = "Nasdaq"
# Exchange column of otherlisted.txt (Nasdaq Trader symbol directory definitions).
OTHER_EXCHANGES = {
    "A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX",
}

_FILE_TIME = re.compile(r"File Creation Time:\s*(\d{2})(\d{2})(\d{4})")


def normalize_symbol(raw: str) -> str:
    """Upper case, and SEC-style dashes (BRK-B) written like Nasdaq writes them (BRK.B)."""
    return raw.strip().upper().replace("-", ".")


def nasdaq_style(symbol: str) -> str | None:
    """The Nasdaq Trader spelling of an SEC-style suffix, or None when there is none.

    Preferred BAC.PL -> BAC$L, unit AAC.UN -> AAC.U, warrant AAC.WT -> AAC.W, right
    AIIA.RI -> AIIA.R. Only a candidate: callers use it when that symbol really exists.
    """
    base, _, suffix = symbol.partition(".")
    if suffix in ("UN", "WT", "RI"):
        return f"{base}.{suffix[0]}"
    if suffix.startswith("P") and len(suffix) <= 2:
        return f"{base}${suffix[1:]}"
    return None


def _read_pipe_file(text: str, required: tuple[str, ...]):
    """(rows as dicts, as-of date). Columns are found by NAME, so a new column is harmless."""
    lines = [ln.rstrip("\r") for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise RefDataFormatError("empty file")
    header = lines[0].split("|")
    missing = [c for c in required if c not in header]
    if missing:
        raise RefDataFormatError(f"unexpected header, missing columns: {missing}")
    as_of = None
    rows = []
    for line in lines[1:]:
        m = _FILE_TIME.match(line)
        if m:
            month, day, year = (int(g) for g in m.groups())
            try:
                as_of = date(year, month, day)
            except ValueError:
                as_of = None
            continue
        parts = line.split("|")
        if len(parts) < len(required):
            continue  # a malformed line is skipped, not fatal (the file has ~12,000 rows)
        rows.append(dict(zip(header, parts, strict=False)))
    if not rows:
        raise RefDataFormatError("no data rows")
    return rows, as_of


def parse_nasdaqlisted(text: str) -> ParsedList:
    rows, as_of = _read_pipe_file(text, ("Symbol", "Security Name", "Test Issue", "ETF"))
    return ParsedList([
        Security(
            symbol=normalize_symbol(r["Symbol"]), name=r["Security Name"].strip(),
            exchange=NASDAQ_EXCHANGE, is_etf=r["ETF"].strip().upper() == "Y",
            is_test=r["Test Issue"].strip().upper() == "Y",
        ) for r in rows if r["Symbol"].strip()
    ], as_of)


def parse_otherlisted(text: str) -> ParsedList:
    rows, as_of = _read_pipe_file(text, ("ACT Symbol", "Security Name", "Exchange", "ETF", "Test Issue"))
    out = []
    for r in rows:
        code = r["Exchange"].strip().upper()
        if not r["ACT Symbol"].strip():
            continue
        out.append(Security(
            symbol=normalize_symbol(r["ACT Symbol"]), name=r["Security Name"].strip(),
            exchange=OTHER_EXCHANGES.get(code, f"exchange code {code}"),
            is_etf=r["ETF"].strip().upper() == "Y", is_test=r["Test Issue"].strip().upper() == "Y",
        ))
    return ParsedList(out, as_of)


def parse_sec_tickers(text: str) -> list[SecEntry]:
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise TypeError("top level is not an object")
        return [
            SecEntry(int(v["cik_str"]), normalize_symbol(str(v["ticker"])), str(v["title"]).strip())
            for v in data.values()
        ]
    except (ValueError, TypeError, KeyError) as exc:
        raise RefDataFormatError(f"not the SEC company_tickers.json shape: {type(exc).__name__}") from exc


class RefIndex:
    """All securities by symbol, plus the lookups the card rules need (built once)."""

    def __init__(
        self, securities: Iterable[Security], sources: list[dict[str, str]], *, demo: bool = False,
    ) -> None:
        self.securities: list[Security] = sorted(securities, key=lambda s: s.symbol)
        self.sources = sources
        self.demo = demo
        self.by_symbol = {s.symbol: s for s in self.securities}
        self.by_cik: dict[int, list[Security]] = {}
        self.by_core_name: dict[str, list[Security]] = {}
        self.by_first_word: dict[str, list[Security]] = {}
        self.by_caps_token: dict[str, list[Security]] = {}
        for s in self.securities:
            if s.cik is not None:
                self.by_cik.setdefault(s.cik, []).append(s)
            if s.is_test:
                continue
            if s.is_etf:
                for tok in all_caps_tokens(s.name):
                    self.by_caps_token.setdefault(tok, []).append(s)
            else:
                core = core_name(s.name)
                if core:
                    self.by_core_name.setdefault(core, []).append(s)
            word = first_word(s.name)
            if word:
                self.by_first_word.setdefault(word.upper(), []).append(s)

    def get(self, symbol: str) -> Security | None:
        return self.by_symbol.get(symbol) or self.by_symbol.get(nasdaq_style(symbol) or "")

    @classmethod
    def build(
        cls,
        nasdaq: ParsedList | None = None,
        other: ParsedList | None = None,
        sec: list[SecEntry] | None = None,
        *,
        sec_as_of: date | None = None,
        demo: bool = False,
    ) -> RefIndex:
        merged: dict[str, Security] = {}
        for parsed in (nasdaq, other):  # Nasdaq file wins if a symbol is in both
            for s in (parsed.securities if parsed else []):
                merged.setdefault(s.symbol, s)
        for e in sec or []:
            have = merged.get(e.ticker) or merged.get(nasdaq_style(e.ticker) or "")
            if have is not None:
                if have.cik is None:
                    merged[have.symbol] = Security(**{**have.__dict__, "cik": e.cik})
            else:  # an SEC-only registrant, e.g. an OTC company the Nasdaq lists do not carry
                merged[e.ticker] = Security(e.ticker, e.title, None, None, False, e.cik)
        sources = []
        if nasdaq or other:
            dates = [p.as_of for p in (nasdaq, other) if p and p.as_of]
            as_of = min(dates) if dates else None
            sources.append({"id": "nasdaq_trader", "as_of": as_of.isoformat() if as_of else ""})
        if sec is not None:
            sources.append({"id": "sec_company_tickers", "as_of": sec_as_of.isoformat() if sec_as_of else ""})
        if demo:  # one honest source line for the fictional file, not "Nasdaq Trader"
            as_of = min((p.as_of for p in (nasdaq, other) if p and p.as_of), default=None)
            sources = [{"id": "demo_reference", "as_of": as_of.isoformat() if as_of else ""}]
        return cls(merged.values(), sources, demo=demo)
