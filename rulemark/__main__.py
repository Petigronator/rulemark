"""`python -m rulemark` starts the web app (demo market) on 127.0.0.1:8000."""
import uvicorn

from rulemark.app import create_app, this_pc_only
from rulemark.config import get_settings
from rulemark.rules import RuleBook
from rulemark.speech import Speaker
from rulemark.storage import sqlite_path


def main() -> None:
    settings = get_settings()
    print(f"Rulemark demo: http://{settings.app_host}:{settings.app_port}  (Ctrl+C to stop)", flush=True)
    app = create_app(settings, rules=RuleBook(sqlite_path(settings.database_url)),
                     speaker=Speaker())
    if settings.app_host in ("127.0.0.1", "localhost"):
        this_pc_only(app)
    uvicorn.run(app, host=settings.app_host, port=settings.app_port,
                log_level="info")


if __name__ == "__main__":
    main()
