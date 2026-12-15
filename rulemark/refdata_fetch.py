"""Personal mode only: download the public symbol lists once a day into a local cache.

NOT used by the demo or the public desktop build (they use demo_refdata.py, fictional).

  Nasdaq Trader  nasdaqlisted.txt, otherlisted.txt   no key needed
  SEC            company_tickers.json                needs a User-Agent with your name and
                                                     email: SEC_USER_AGENT in the git-ignored
                                                     .env. It is sent only to the SEC and is
                                                     never logged, printed or stored.

The cache lives outside the repo and outside OneDrive (%LOCALAPPDATA%\\Rulemark\\refdata).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx

from rulemark.refdata import (
    RefDataFormatError,
    RefIndex,
    parse_nasdaqlisted,
    parse_otherlisted,
    parse_sec_tickers,
)

log = logging.getLogger("rulemark.refdata")

NASDAQ_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/{}"
SEC_URL = "https://www.sec.gov/files/{}"
# name -> (url, parser). A parser raising RefDataFormatError means "this is not that file".
FILES = {
    "nasdaqlisted.txt": (NASDAQ_URL.format("nasdaqlisted.txt"), parse_nasdaqlisted),
    "otherlisted.txt": (NASDAQ_URL.format("otherlisted.txt"), parse_otherlisted),
    "company_tickers.json": (SEC_URL.format("company_tickers.json"), parse_sec_tickers),
}
# A generic identifier for Nasdaq: no personal data goes to anyone but the SEC.
GENERIC_USER_AGENT = "Rulemark-personal-use/0.1"

Fetch = Callable[[str, dict], bytes]

# Ids of the notes the card can show (words live in i18n.json).
NOTE_IDS = ("sec_skipped_no_user_agent", "sec_skipped_bad_user_agent", "download_failed_used_older_copy", "download_failed")

# Seconds before a failed download is tried again (on a lookup, never in the background).
RETRY_MISSING = 60.0  # a list is missing: the card is incomplete
RETRY_OLDER_COPY = 900.0  # yesterday's copy works fine meanwhile


class RefDataUnavailable(RuntimeError):
    """No Nasdaq list at all: neither downloaded nor cached."""


def default_cache_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "Rulemark" / "refdata"


def http_fetch(url: str, headers: dict) -> bytes:
    # httpx errors name the URL, never the request headers, so the User-Agent cannot leak.
    r = httpx.get(url, headers=headers, timeout=30.0, follow_redirects=True)
    r.raise_for_status()
    return r.content


class RefDataLoader:
    """Gives the current RefIndex; downloads each list at most once per calendar day."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        sec_user_agent: str | None = None,
        *,
        fetch: Fetch = http_fetch,
        today: Callable[[], date] = date.today,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        ua = (sec_user_agent or "").strip()
        # HTTP headers carry plain ASCII on one line; a Hebrew name cannot be sent.
        self._ua_bad = bool(ua) and not (ua.isascii() and ua.isprintable())
        self._ua = ua if ua and not self._ua_bad else None
        self._fetch = fetch
        self._today = today
        self._clock = clock
        self._lock = threading.Lock()
        self._index: RefIndex | None = None
        self._notes: list[str] = []
        self._built_on: date | None = None
        self._retry_at: float | None = None  # None: every list is from today

    def __repr__(self) -> str:  # the User-Agent must not show up in a repr or a traceback
        return f"RefDataLoader(cache_dir={str(self.cache_dir)!r}, sec={'on' if self._ua else 'off'})"

    def get(self) -> tuple[RefIndex, list[str]]:
        with self._lock:
            today = self._today()
            retry = self._retry_at is not None and self._clock() >= self._retry_at
            if self._index is None or self._built_on != today or retry:
                # Raises when there is no list at all; nothing is remembered then, so the
                # next lookup tries again at once.
                self._index, self._notes = self._refresh(today)
                self._built_on = today
                wait = (RETRY_MISSING if "download_failed" in self._notes else RETRY_OLDER_COPY
                        if "download_failed_used_older_copy" in self._notes else None)
                self._retry_at = None if wait is None else self._clock() + wait
            return self._index, list(self._notes)

    # ---------- internals ----------

    # A small stamp file records the day each file was downloaded. File timestamps are not
    # used: they change when a folder is copied or synced, a stamp does not.
    def _stamps(self) -> dict[str, str]:
        try:
            return json.loads((self.cache_dir / "downloaded_on.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _stamp(self, name: str, today: date) -> None:
        stamps = self._stamps() | {name: today.isoformat()}
        (self.cache_dir / "downloaded_on.json").write_text(json.dumps(stamps), encoding="utf-8")

    def _is_fresh(self, name: str, today: date) -> bool:
        return (self.cache_dir / name).is_file() and self._stamps().get(name) == today.isoformat()

    def _ensure(self, name: str, today: date, notes: list[str]) -> str | None:
        """Text of the file, downloading it first if the copy on disk is not from today."""
        url, parser = FILES[name]
        path = self.cache_dir / name
        if not self._is_fresh(name, today):
            headers = {"User-Agent": self._ua if name == "company_tickers.json" else GENERIC_USER_AGENT}
            try:
                text = self._fetch(url, headers).decode("utf-8", errors="replace")
                parser(text)  # refuse an error page before it replaces a good copy
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(path)
                self._stamp(name, today)
                log.info("refdata: downloaded %s", name)
            except (OSError, httpx.HTTPError, RefDataFormatError) as exc:
                log.warning("refdata: download of %s failed (%s)", name, type(exc).__name__)
                notes.append("download_failed_used_older_copy" if path.is_file() else "download_failed")
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    def _refresh(self, today: date) -> tuple[RefIndex, list[str]]:
        notes: list[str] = []
        nasdaq_text = self._ensure("nasdaqlisted.txt", today, notes)
        other_text = self._ensure("otherlisted.txt", today, notes)
        if nasdaq_text is None and other_text is None:
            raise RefDataUnavailable("no Nasdaq Trader list downloaded or cached")
        sec = None
        sec_as_of = None
        if self._ua_bad:
            notes.append("sec_skipped_bad_user_agent")
            log.warning("refdata: SEC skipped, SEC_USER_AGENT in .env must be plain English letters")
        elif self._ua is None:
            notes.append("sec_skipped_no_user_agent")
            log.info("refdata: SEC skipped, SEC_USER_AGENT is not set in .env; using Nasdaq Trader only")
        else:
            sec_text = self._ensure("company_tickers.json", today, notes)
            if sec_text is not None:
                sec = parse_sec_tickers(sec_text)
                stamp = self._stamps().get("company_tickers.json")
                sec_as_of = date.fromisoformat(stamp) if stamp else None
        index = RefIndex.build(
            nasdaq=parse_nasdaqlisted(nasdaq_text) if nasdaq_text else None,
            other=parse_otherlisted(other_text) if other_text else None,
            sec=sec, sec_as_of=sec_as_of,
        )
        return index, notes
