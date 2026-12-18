"""The viewing log (concept I2): how many times you switched to a ticker or came back to it.

Product rules (legal check I2, decisions 30, 31, 35, 37):
  - nothing is stored before the user said yes, or after they said no;
  - it shows counts and times only: no judgement, no comparison, and it triggers nothing;
  - two editions. "personal" keeps the log in a file for 30 days. "public" (the download) keeps
    it in memory only, so closing the app erases it, and so does a crash;
  - the public edition is the default: only an explicit file path makes it personal, so a
    mistake keeps less, not more.
"""
import contextlib
import logging
import sqlite3
import time
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import NamedTuple

from rulemark.kept_notes import KeptNotes, pc_time_ms
from rulemark.log_store import LogStore

MERGE_MS = 1000  # actions up to one second after the first count as one check
KEEP_DAYS = 30
MINUTE_MS = 60_000
DAY_MS = 24 * 60 * MINUTE_MS

log = logging.getLogger("rulemark.viewing_log")


class Clock:
    """The PC clock and time zone. Tests replace it with one they can move."""

    def __init__(self, zone: tzinfo | None = None) -> None:
        self._zone = zone  # None: the time zone of this PC

    def now_ms(self) -> int:
        return pc_time_ms()

    def steady_ms(self) -> int:
        """Only for measuring short gaps: never jumps when the PC clock is corrected."""
        return time.monotonic_ns() // 1_000_000

    def midnight(self, days_ago: int = 0) -> int:
        """When that calendar day began. Not "24 hours ago": clock changes make days of 23 or 25 hours."""
        day = datetime.fromtimestamp(self.now_ms() / 1000, self._zone).date() - timedelta(days=days_ago)
        return int(datetime.combine(day, datetime.min.time(), self._zone).timestamp() * 1000)


class Window(NamedTuple):
    name: str
    start: int
    end: int


class LatestCheck(NamedTuple):
    check_id: int
    steady_ms: int


class ViewingLog:
    def __init__(self, notes: KeptNotes, path: Path | None = None, clock: Clock | None = None) -> None:
        self.notes = notes
        self.edition = "public" if path is None else "personal"
        self._path = path
        self._clock = clock or Clock()
        self._latest: dict[str, LatestCheck] = {}  # user -> the check that later actions may join
        self._store: LogStore | None = None  # None while the file cannot be read
        with contextlib.suppress(sqlite3.DatabaseError):  # the rest of the app works without the log
            self._open_store()

    def close(self) -> None:
        self._close_store()
        self.notes.close()

    # ---------- what the user does ----------

    def check(self, user_id: str, symbol: str, kind: str) -> None:
        """One action: kind "select" (chose a ticker) or "return" (came back to the window)."""
        if self.notes.answer(user_id, self.edition) is not True or self._store is None:
            return
        try:
            self._delete_old_checks()
            self._add_or_merge(user_id, symbol, kind)
        except sqlite3.DatabaseError:
            log.warning("an action could not be stored")  # without the ticker

    def set_recording(self, user_id: str, on: bool) -> None:
        """The answer alone decides whether anything is stored. So it is saved first when stopping
        and last when starting: a crash in between leaves recording off."""
        self._latest.pop(user_id, None)
        if not on:
            self.notes.save_answer(user_id, self.edition, False)
        if self._store:
            with contextlib.suppress(sqlite3.DatabaseError):  # stopping must work also then
                self._match_answer(user_id, on)
        if on:
            self.notes.save_answer(user_id, self.edition, True)

    def delete(self, user_id: str) -> None:
        """Erases all checks and pauses. Recording stays on or off as it was; rules are kept."""
        self._latest.pop(user_id, None)
        try:
            self._working_store().delete_user(user_id)
        except sqlite3.DatabaseError:
            self._replace_damaged_file()
        answer = self.notes.answer(user_id, self.edition)
        if answer is None:
            return
        now = self._clock.now_ms()
        self._store.save_start(user_id, started=now, deleted=now)
        if not answer:
            self._store.start_pause(user_id, now)

    # ---------- what the screen shows ----------

    def summary(self, user_id: str) -> dict:
        """Lists of times and no counts: the screen shows the length of each list, so the number
        and the list can never differ."""
        about = {"edition": self.edition, "answer": self.notes.answer(user_id, self.edition),
                 "keep_days": KEEP_DAYS if self._path else None}
        try:
            store = self._working_store()
            self._delete_old_checks()
            return {**about, "readable": True, **self._read(store, user_id, bool(about["answer"]))}
        except sqlite3.DatabaseError:
            self._close_store()  # opened again at the next try
            return {**about, "readable": False, "cards": self._cards(user_id, [], [])}

    def _read(self, store: LogStore, user_id: str, is_recording: bool) -> dict:
        windows = self._windows()
        oldest = min(window.start for window in windows)
        started = store.start_of_log(user_id)
        pauses = store.pauses(user_id, since=oldest)
        return {
            "started": started,
            "deleted": store.last_deletion(user_id),
            "pauses": pauses,
            "windows": [{"id": window.name, "from": window.start, "to": window.end,
                         "recorded": is_recording or _was_recorded(window, started, pauses)}
                        for window in windows],
            "cards": self._cards(user_id, store.checks(user_id, oldest, self._clock.now_ms()), windows),
        }

    def _windows(self) -> list[Window]:
        now = self._clock.now_ms()
        this_minute = now - now % MINUTE_MS  # a whole minute, so every time fits the printed range
        windows = [Window("20m", this_minute - 20 * MINUTE_MS, now),
                   Window("today", self._clock.midnight(), now)]
        if self._path:
            windows.append(Window("7d", self._clock.midnight(days_ago=6), now))
        return windows

    def _cards(self, user_id: str, checks: list[tuple[str, int]], windows: list[Window]) -> list[dict]:
        """One card for each ticker that was counted or has a rule, alphabetically."""
        rules = self.notes.own_rules(user_id)
        symbols = {symbol for symbol, _ in checks} | set(rules)
        return [{"symbol": symbol, "rule": rules.get(symbol),
                 "times": {window.name: [time for checked, time in checks
                                         if checked == symbol and time >= window.start]
                           for window in windows}}
                for symbol in sorted(symbols)]

    # ---------- helpers ----------

    def _add_or_merge(self, user_id: str, symbol: str, kind: str) -> None:
        steady = self._clock.steady_ms()
        latest = self._latest.get(user_id)
        if latest and steady - latest.steady_ms <= MERGE_MS:
            if kind == "select":  # a return says nothing about which ticker was chosen
                self._store.change_symbol(latest.check_id, symbol)
            return
        check_id = self._store.add_check(user_id, symbol, self._clock.now_ms())
        self._latest[user_id] = LatestCheck(check_id, steady)

    def _match_answer(self, user_id: str, is_recording: bool) -> None:
        """Makes the stored start and pauses agree with the answer."""
        now = self._clock.now_ms()
        has_started = self._store.start_of_log(user_id) is not None
        if is_recording:
            if not has_started:
                self._store.save_start(user_id, now)
            self._store.end_pause(user_id, now)
        elif has_started and not self._store.is_paused(user_id):
            self._store.start_pause(user_id, now)

    def _delete_old_checks(self) -> None:
        if self._path:
            self._store.delete_before(self._clock.now_ms() - KEEP_DAYS * DAY_MS)

    # ---------- the file ----------

    def _working_store(self) -> LogStore:
        if self._store is None:
            self._open_store()
        return self._store

    def _open_store(self) -> None:
        self._store = LogStore(self._path)
        try:
            self._delete_old_checks()
            for user_id, is_recording in self.notes.answers(self.edition).items():
                self._match_answer(user_id, is_recording)  # repairs a crash between the two
        except sqlite3.DatabaseError:
            self._close_store()
            raise

    def _close_store(self) -> None:
        if self._store:
            self._store.close()
        self._store = None

    def _replace_damaged_file(self) -> None:
        self._close_store()
        if self._path:
            self._path.unlink(missing_ok=True)
        self._open_store()


def _was_recorded(window: Window, started: int | None, pauses: list[dict]) -> bool:
    """Whether recording was on during any part of the window."""
    if started is None:
        return False
    first = max(window.start, started)
    time_off = sum(max(0, (pause["to"] or window.end) - max(pause["from"], first)) for pause in pauses)
    return window.end - first > time_off
