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

    database_url: str = "sqlite:///data/rulemark.sqlite"


@lru_cache
def get_settings() -> Settings:
    return Settings()
