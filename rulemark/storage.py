"""How Rulemark opens its SQLite files. Everything the user writes stays on this PC."""
import sqlite3
from pathlib import Path


def sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError("DATABASE_URL must start with sqlite:/// in this version")
    return Path(database_url.removeprefix(prefix))


def open_database(path: Path | str | None) -> sqlite3.Connection:
    """Without a path everything is kept in memory and gone at the end."""
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # Used only from the server's event loop, which may run in another thread (desktop).
    db = sqlite3.connect(path or ":memory:", check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA secure_delete = ON")  # overwrite deleted text with zeros
    except sqlite3.DatabaseError:  # not a database, or damaged
        db.close()  # Windows cannot delete or replace a file that is still open
        raise
    return db
