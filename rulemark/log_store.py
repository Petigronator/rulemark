"""The SQL of the viewing log (concept I2). What is counted and shown is decided in viewing_log.py.

All times are milliseconds since 1970 (UTC) by the PC clock. `user_id` is in every query about
one user. Any method can raise sqlite3.DatabaseError when the file is damaged.
"""
import sqlite3
from pathlib import Path

from rulemark.storage import open_database

_CREATE_TABLES = (
    """CREATE TABLE IF NOT EXISTS checks (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        symbol  TEXT NOT NULL,
        time    INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pauses (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        started INTEGER NOT NULL,
        ended   INTEGER  -- empty while recording is still off
    )""",
    """CREATE TABLE IF NOT EXISTS log_state (
        user_id TEXT PRIMARY KEY,
        started INTEGER NOT NULL,
        deleted INTEGER  -- when the user last deleted the log, empty if never
    )""",
)


class LogStore:
    def __init__(self, path: Path | None = None) -> None:
        self._db = open_database(path)
        try:
            for create_table in _CREATE_TABLES:
                self._db.execute(create_table)
        except sqlite3.DatabaseError:
            self._db.close()
            raise

    def close(self) -> None:
        self._db.close()

    # ---------- checks ----------

    def add_check(self, user_id: str, symbol: str, time: int) -> int:
        inserted = self._db.execute(
            "INSERT INTO checks (user_id, symbol, time) VALUES (?, ?, ?)", (user_id, symbol, time))
        return inserted.lastrowid

    def change_symbol(self, check_id: int, symbol: str) -> None:
        self._db.execute("UPDATE checks SET symbol = ? WHERE id = ?", (symbol, check_id))

    def checks(self, user_id: str, since: int, until: int) -> list[tuple[str, int]]:
        """(symbol, time) of each check, oldest first."""
        rows = self._db.execute(
            "SELECT symbol, time FROM checks WHERE user_id = ? AND time BETWEEN ? AND ? ORDER BY time, id",
            (user_id, since, until))
        return [(row["symbol"], row["time"]) for row in rows]

    # ---------- pauses: times when recording was off ----------

    def is_paused(self, user_id: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM pauses WHERE user_id = ? AND ended IS NULL", (user_id,)).fetchone()
        return row is not None

    def start_pause(self, user_id: str, time: int) -> None:
        self._db.execute("INSERT INTO pauses (user_id, started) VALUES (?, ?)", (user_id, time))

    def end_pause(self, user_id: str, time: int) -> None:
        self._db.execute("UPDATE pauses SET ended = ? WHERE user_id = ? AND ended IS NULL", (time, user_id))

    def pauses(self, user_id: str, since: int) -> list[dict]:
        """The pauses that were not over yet at `since`, oldest first. "to" is None while still off."""
        rows = self._db.execute(
            "SELECT started, ended FROM pauses WHERE user_id = ? AND (ended IS NULL OR ended > ?) ORDER BY id",
            (user_id, since))
        return [{"from": row["started"], "to": row["ended"]} for row in rows]

    # ---------- start and deletion ----------

    def start_of_log(self, user_id: str) -> int | None:
        row = self._db.execute("SELECT started FROM log_state WHERE user_id = ?", (user_id,)).fetchone()
        return None if row is None else row["started"]

    def last_deletion(self, user_id: str) -> int | None:
        row = self._db.execute("SELECT deleted FROM log_state WHERE user_id = ?", (user_id,)).fetchone()
        return None if row is None else row["deleted"]

    def save_start(self, user_id: str, started: int, deleted: int | None = None) -> None:
        self._db.execute(
            "REPLACE INTO log_state (user_id, started, deleted) VALUES (?, ?, ?)", (user_id, started, deleted))

    def delete_before(self, time: int) -> None:
        """Of all users: the 30 days are the same for everybody."""
        self._db.execute("DELETE FROM checks WHERE time < ?", (time,))
        self._db.execute("DELETE FROM pauses WHERE ended < ?", (time,))

    def delete_user(self, user_id: str) -> None:
        for table in ("checks", "pauses", "log_state"):
            self._db.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
