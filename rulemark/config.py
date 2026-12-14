"""All settings come from environment variables or a git-ignored .env file."""
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: .env.example ships with empty placeholders; an empty
    # value must mean "not set" (use the default), not "set to empty string".
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore"
    )

    # Working name; the brand is not final (decisions.md #5).
    app_display_name: str = "Rulemark"

    # Secrets are SecretStr so they print as '**********' in repr/logs.
    alpaca_api_key: SecretStr | None = None
    alpaca_api_secret: SecretStr | None = None
    finnhub_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    app_access_token: SecretStr | None = None
    # Your name and email, sent only to the SEC when it is asked for company_tickers.json
    # (the SEC requires a contact in the User-Agent). Personal data: kept like a secret.
    sec_user_agent: SecretStr | None = None

    # Web server. 127.0.0.1 = reachable from this PC only. Binding to 0.0.0.0 (LAN)
    # is a deliberate, later choice and needs APP_ACCESS_TOKEN (plan 3d).
    app_host: str = "127.0.0.1"
    app_port: int = 8000

    # Demo mode: seeded fictional market, played at DEMO_SPEED simulated seconds
    # per real second (60 = one market minute per second).
    demo_seed: int = 7
    demo_speed: float = 60.0

    database_url: str = "sqlite:///data/rulemark.sqlite"


@lru_cache
def get_settings() -> Settings:
    return Settings()
