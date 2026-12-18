"""What the viewing log (concept I2) keeps after closing in every edition:

  - the answer to "may Rulemark record?", separately for each edition, because a yes to
    "erased when you close" is not a yes to "kept for 30 days";
  - "My rule": one free text per ticker, word for word. It triggers nothing and has no price.

Lives in the same file as the levels and messages of I1 (rules.py), in its own tables.
"""
import time
from collections.abc import Callable
from pathlib import Path

from rulemark.storage import open_database

MAX_OWN_RULE = 500

_CREATE_ANSWERS = """
    CREATE TABLE IF NOT EXISTS log_answer (
        user_id TEXT NOT NULL,
        edition TEXT NOT NULL,
        record  INTEGER NOT NULL,  -- 1 yes, 0 no; no row means not answered
        changed INTEGER NOT NULL,
        PRIMARY KEY (user_id, edition)
    )"""
_CREATE_OWN_RULES = """
    CREATE TABLE IF NOT EXISTS own_rules (
        user_id TEXT NOT NULL,
        symbol  TEXT NOT NULL,
        text    TEXT NOT NULL,
        saved   INTEGER NOT NULL,
        PRIMARY KEY (user_id, symbol)
    )"""


class OwnRuleError(ValueError):
    """Refused text; `code` is translated on the screen (i18n: log.error.<code>)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def pc_time_ms() -> int:
    return time.time_ns() // 1_000_000


class KeptNotes:
    def __init__(self, path: Path | str | None = None, now_ms: Callable[[], int] = pc_time_ms) -> None:
        self._db = open_database(path)
        self._db.execute(_CREATE_ANSWERS)
        self._db.execute(_CREATE_OWN_RULES)
        self._now_ms = now_ms

    def close(self) -> None:
        self._db.close()

    # ---------- the answer ----------

    def answer(self, user_id: str, edition: str) -> bool | None:
        """None: not answered yet."""
        row = self._db.execute(
            "SELECT record FROM log_answer WHERE user_id = ? AND edition = ?", (user_id, edition)).fetchone()
        return None if row is None else bool(row["record"])

    def answers(self, edition: str) -> dict[str, bool]:
        """user -> answer, for everybody who answered in this edition."""
        rows = self._db.execute("SELECT user_id, record FROM log_answer WHERE edition = ?", (edition,))
        return {row["user_id"]: bool(row["record"]) for row in rows}

    def save_answer(self, user_id: str, edition: str, record: bool) -> None:
        self._db.execute(
            "REPLACE INTO log_answer (user_id, edition, record, changed) VALUES (?, ?, ?, ?)",
            (user_id, edition, int(record), self._now_ms()))

    # ---------- "My rule" ----------

    def own_rules(self, user_id: str) -> dict[str, dict]:
        """symbol -> its text and when it was saved."""
        rows = self._db.execute("SELECT symbol, text, saved FROM own_rules WHERE user_id = ?", (user_id,))
        return {row["symbol"]: {"text": row["text"], "saved": row["saved"]} for row in rows}

    def save_own_rule(self, user_id: str, symbol: str, text: str) -> None:
        if not text.strip():
            raise OwnRuleError("blank")
        if len(text) > MAX_OWN_RULE:
            raise OwnRuleError("too_long")
        self._db.execute(
            "REPLACE INTO own_rules (user_id, symbol, text, saved) VALUES (?, ?, ?, ?)",
            (user_id, symbol, text, self._now_ms()))

    def delete_own_rule(self, user_id: str, symbol: str) -> None:
        self._db.execute("DELETE FROM own_rules WHERE user_id = ? AND symbol = ?", (user_id, symbol))
