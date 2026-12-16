"""Your own levels, each with a message from you to yourself (concept I1).

You choose a price level while calm and leave a message in your own words. When the price
reaches the level, the message is waiting. Product rules (legal check I1):
  - the content is only the user's; nothing here suggests a level or a wording;
  - the only trigger is the level the user set, never a conclusion of the system;
  - everything stays in one file on this PC; deleting really erases it.

SQLite from the standard library, so nothing to install. `user_id` is in every query: with
more users later, this class is the only place that changes.
"""
import math
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

MAX_RULES = 50
MAX_NOTE = 500

_CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS rules (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id   TEXT NOT NULL,
        symbol    TEXT NOT NULL,
        level     REAL NOT NULL,
        direction TEXT NOT NULL,              -- "down": reached from above, "up": from below
        note      TEXT NOT NULL,
        created   TEXT NOT NULL,
        reached   INTEGER,                    -- market time, empty while waiting
        seen      INTEGER NOT NULL DEFAULT 0  -- 1 after the user closed the message
    )"""
_COLUMNS = "id, symbol, level, direction, note, created, reached, seen"  # what the screen gets


class RuleError(ValueError):
    """Refused input; `code` is translated on the screen (i18n: rules.error.<code>)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WaitingLevel(NamedTuple):
    rule_id: int
    level: float
    direction: str

    def is_reached_by(self, price: float) -> bool:
        return price <= self.level if self.direction == "down" else price >= self.level


def sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError("DATABASE_URL must start with sqlite:/// in this version")
    return Path(database_url.removeprefix(prefix))


class RuleBook:
    def __init__(self, path: Path | str | None = None) -> None:
        """Without a path everything is kept in memory and gone at the end."""
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Used only from the server's event loop, which may run in another thread (desktop).
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA secure_delete = ON")  # overwrite deleted messages with zeros
        self._db.execute(_CREATE_TABLE)
        self._load_waiting()

    def close(self) -> None:
        self._db.close()

    # ---------- the user's side ----------

    def add(self, user_id: str, symbol: str, level: float, price: float, note: str = "") -> dict:
        """`price` is the latest price: it decides from which side the level is reached."""
        self._check_new(user_id, level, price, note)
        direction = "down" if level < price else "up"
        created = datetime.now(UTC).isoformat(timespec="seconds")
        inserted = self._db.execute(
            "INSERT INTO rules (user_id, symbol, level, direction, note, created) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, symbol, level, direction, note.strip(), created))
        self._load_waiting()
        return self._rule(inserted.lastrowid)

    def rules_of(self, user_id: str) -> list[dict]:
        rows = self._db.execute(
            f"SELECT {_COLUMNS} FROM rules WHERE user_id = ? ORDER BY id", (user_id,))
        return [_as_dict(row) for row in rows]

    def mark_seen(self, user_id: str, rule_id: int) -> bool:
        """False when this user has no such rule."""
        updated = self._db.execute(
            "UPDATE rules SET seen = 1 WHERE id = ? AND user_id = ?", (rule_id, user_id))
        return updated.rowcount > 0

    def delete(self, user_id: str, rule_id: int) -> bool:
        """False when this user has no such rule."""
        deleted = self._db.execute(
            "DELETE FROM rules WHERE id = ? AND user_id = ?", (rule_id, user_id))
        self._load_waiting()
        return deleted.rowcount > 0

    def delete_all(self, user_id: str) -> None:
        self._db.execute("DELETE FROM rules WHERE user_id = ?", (user_id,))
        self._load_waiting()

    # ---------- the market's side ----------

    def on_price(self, symbol: str, price: float, time: int) -> list[dict]:
        """The rules this trade reached, now marked as reached. `time` is market time."""
        waiting = self._waiting.get(symbol, [])
        reached = [w for w in waiting if w.is_reached_by(price)]
        if not reached:
            return []  # nearly every trade ends here
        self._waiting[symbol] = [w for w in waiting if w not in reached]
        for w in reached:
            self._db.execute("UPDATE rules SET reached = ? WHERE id = ?", (time, w.rule_id))
        return [self._rule(w.rule_id) for w in reached]

    # ---------- helpers ----------

    def _check_new(self, user_id: str, level: float, price: float, note: str) -> None:
        if not math.isfinite(level) or level <= 0:
            raise RuleError("level")
        if level == price:
            raise RuleError("level_is_price")
        if len(note) > MAX_NOTE:
            raise RuleError("note")
        if len(self.rules_of(user_id)) >= MAX_RULES:
            raise RuleError("too_many")

    def _load_waiting(self) -> None:
        """Keeps the waiting levels in memory: they are compared with every single trade."""
        self._waiting: dict[str, list[WaitingLevel]] = {}
        rows = self._db.execute(
            "SELECT id, symbol, level, direction FROM rules WHERE reached IS NULL ORDER BY id")
        for row in rows:
            waiting = WaitingLevel(row["id"], row["level"], row["direction"])
            self._waiting.setdefault(row["symbol"], []).append(waiting)

    def _rule(self, rule_id: int) -> dict:
        row = self._db.execute(f"SELECT {_COLUMNS} FROM rules WHERE id = ?", (rule_id,)).fetchone()
        return _as_dict(row)


def _as_dict(row: sqlite3.Row) -> dict:
    return {**dict(row), "seen": bool(row["seen"])}
