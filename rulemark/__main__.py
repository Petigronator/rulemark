"""`python -m rulemark` starts the web app (demo market) on 127.0.0.1:8000."""
import uvicorn

from rulemark.app import create_app, this_pc_only
from rulemark.config import get_settings
from rulemark.kept_notes import KeptNotes
from rulemark.rules import RuleBook
from rulemark.speech import Speaker
from rulemark.storage import sqlite_path
from rulemark.viewing_log import ViewingLog


def main() -> None:
    settings = get_settings()
    print(f"Rulemark demo: http://{settings.app_host}:{settings.app_port}  (Ctrl+C to stop)", flush=True)
    notes_file = sqlite_path(settings.database_url)
    app = create_app(settings, rules=RuleBook(notes_file), speaker=Speaker(),
                     viewing_log=ViewingLog(KeptNotes(notes_file), notes_file.with_name("viewing-log.sqlite")))
    if settings.app_host in ("127.0.0.1", "localhost"):
        this_pc_only(app)
    uvicorn.run(app, host=settings.app_host, port=settings.app_port,
                log_level="info", access_log=False)  # requests name the tickers viewed


if __name__ == "__main__":
    main()
