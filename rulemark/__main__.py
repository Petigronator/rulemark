"""`python -m rulemark` starts the web app (demo market) on 127.0.0.1:8000."""
import uvicorn

from rulemark.app import create_app
from rulemark.config import get_settings


def main() -> None:
    settings = get_settings()
    print(f"Rulemark demo: http://{settings.app_host}:{settings.app_port}  (Ctrl+C to stop)", flush=True)
    uvicorn.run(create_app(settings), host=settings.app_host, port=settings.app_port,
                log_level="info")


if __name__ == "__main__":
    main()
