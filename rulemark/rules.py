"""Your own levels, each with a message from you to yourself (concept I1).

You choose a price level while calm and leave a message: your voice, your words, or both.
When the price reaches the level, the message is waiting. Product rules (legal check I1):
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

MAX_RULES = 50
MAX_NOTE = 500
MAX_AUDIO_BYTES = 2_000_000  # a minute of voice is about 0.25 MB
WEBM_START = b"\x1a\x45\xdf\xa3"

_COLUMNS = ("id, symbol, level, direction, note, created, reached, seen, "
            "audio IS NOT NULL AS has_audio")


class RuleError(ValueError):
    """Refused input; `code` is translated on the screen (i18n: rules.error.<code>)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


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
        self._db.execute("PRAGMA secure_delete = ON")  # overwrite deleted recordings with zeros
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS rules (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "user_id TEXT NOT NULL, symbol TEXT NOT NULL, level REAL NOT NULL, "
            "direction TEXT NOT NULL, note TEXT NOT NULL, audio BLOB, created TEXT NOT NULL, "
            "reached INTEGER, seen INTEGER NOT NULL DEFAULT 0)")
        self._load_waiting()

    def close(self) -> None:
        self._db.close()

    def _load_waiting(self) -> None:
        """Waiting levels by symbol, in memory: they are compared with every single trade."""
        self._waiting: dict[str, list[tuple[int, float, str]]] = {}
        for r in self._db.execute("SELECT id, symbol, level, direction FROM rules "
                                  "WHERE reached IS NULL ORDER BY id"):
            self._waiting.setdefault(r["symbol"], []).append((r["id"], r["level"], r["direction"]))

    @staticmethod
    def _json(row: sqlite3.Row) -> dict:
        return {**dict(row), "seen": bool(row["seen"]), "has_audio": bool(row["has_audio"])}

    def _one(self, rule_id: int) -> dict:
        return self._json(self._db.execute(f"SELECT {_COLUMNS} FROM rules WHERE id = ?", (rule_id,)).fetchone())

    # ---------- the user's side ----------

    def add(self, user_id: str, symbol: str, level: float, price: float, *,
            note: str = "", audio: bytes | None = None) -> dict:
        """`price` is the latest price: it decides from which side the level is reached."""
        if not math.isfinite(level) or level <= 0:
            raise RuleError("level")
        if level == price:
            raise RuleError("level_is_price")
        if len(note) > MAX_NOTE:
            raise RuleError("note")
        if audio is not None and (len(audio) > MAX_AUDIO_BYTES or not audio.startswith(WEBM_START)):
            raise RuleError("audio")
        count = self._db.execute("SELECT COUNT(*) FROM rules WHERE user_id = ?", (user_id,)).fetchone()[0]
        if count >= MAX_RULES:
            raise RuleError("too_many")
        new = self._db.execute(
            "INSERT INTO rules (user_id, symbol, level, direction, note, audio, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, symbol, level, "down" if level < price else "up", note.strip(), audio,
             datetime.now(UTC).isoformat(timespec="seconds")))
        self._load_waiting()
        return self._one(new.lastrowid)

    def rules_of(self, user_id: str) -> list[dict]:
        return [self._json(r) for r in self._db.execute(
            f"SELECT {_COLUMNS} FROM rules WHERE user_id = ? ORDER BY id", (user_id,))]

    def audio(self, user_id: str, rule_id: int) -> bytes | None:
        row = self._db.execute("SELECT audio FROM rules WHERE id = ? AND user_id = ?",
                               (rule_id, user_id)).fetchone()
        return row["audio"] if row else None

    def mark_seen(self, user_id: str, rule_id: int) -> bool:
        return self._db.execute("UPDATE rules SET seen = 1 WHERE id = ? AND user_id = ?",
                                (rule_id, user_id)).rowcount > 0

    def delete(self, user_id: str, rule_id: int) -> bool:
        gone = self._db.execute("DELETE FROM rules WHERE id = ? AND user_id = ?",
                                (rule_id, user_id)).rowcount > 0
        self._load_waiting()
        return gone

    def delete_all(self, user_id: str) -> None:
        self._db.execute("DELETE FROM rules WHERE user_id = ?", (user_id,))
        self._load_waiting()

    # ---------- the market's side ----------

    def on_price(self, symbol: str, price: float, time: int) -> list[dict]:
        """The rules this trade reached, now marked as reached. `time` is market time."""
        waiting = self._waiting.get(symbol)
        if not waiting:
            return []
        hits = [w for w in waiting if (price <= w[1] if w[2] == "down" else price >= w[1])]
        if not hits:
            return []
        self._waiting[symbol] = [w for w in waiting if w not in hits]
        for rule_id, _, _ in hits:
            self._db.execute("UPDATE rules SET reached = ? WHERE id = ?", (time, rule_id))
        return [self._one(rule_id) for rule_id, _, _ in hits]
