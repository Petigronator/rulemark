from pathlib import Path

from rulemark.config import Settings

ENV_NAMES = [
    "APP_DISPLAY_NAME", "ALPACA_API_KEY", "ALPACA_API_SECRET", "FINNHUB_API_KEY",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "APP_ACCESS_TOKEN", "DATABASE_URL", "SEC_USER_AGENT",
]
# Optional tuning knobs: deliberately not in .env.example (no secrets, defaults are fine).
OPTIONAL_ENV_NAMES = ["APP_HOST", "APP_PORT", "DEMO_SEED", "DEMO_SPEED"]


def clean(monkeypatch):
    """Remove real env vars so tests never depend on the developer's machine."""
    for name in ENV_NAMES + OPTIONAL_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_defaults(monkeypatch):
    clean(monkeypatch)
    s = Settings(_env_file=None)
    assert s.app_display_name == "Rulemark"
    assert s.database_url == "sqlite:///data/rulemark.sqlite"
    assert s.alpaca_api_key is None
    assert s.telegram_chat_id is None


def test_display_name_comes_from_env(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setenv("APP_DISPLAY_NAME", "SomethingElse")
    assert Settings(_env_file=None).app_display_name == "SomethingElse"


def test_secrets_are_hidden_in_repr(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setenv("ALPACA_API_KEY", "super-secret-value")
    s = Settings(_env_file=None)
    assert s.alpaca_api_key.get_secret_value() == "super-secret-value"
    assert "super-secret-value" not in repr(s)
    assert "super-secret-value" not in str(s)


def test_env_example_placeholders_mean_defaults(monkeypatch):
    """Copying .env.example to .env unchanged must not break the defaults."""
    clean(monkeypatch)
    example = Path(__file__).parent.parent / ".env.example"
    s = Settings(_env_file=example)
    assert s.app_display_name == "Rulemark"
    assert s.database_url == "sqlite:///data/rulemark.sqlite"
    assert s.alpaca_api_key is None


def test_env_example_has_every_section7_variable_and_no_values():
    example = Path(__file__).parent.parent / ".env.example"
    values = {}
    for line in example.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip()
    assert set(values) == set(ENV_NAMES)
    assert all(v == "" for v in values.values())


def test_server_binds_to_this_pc_only_by_default(monkeypatch):
    clean(monkeypatch)
    s = Settings(_env_file=None)
    assert (s.app_host, s.app_port) == ("127.0.0.1", 8000)
    assert s.demo_speed > 0


def test_sec_user_agent_is_optional_and_hidden(monkeypatch):
    """Your name and email go only to the SEC: never in a repr, log or traceback."""
    clean(monkeypatch)
    assert Settings(_env_file=None).sec_user_agent is None
    monkeypatch.setenv("SEC_USER_AGENT", "Jane Doe jane@example.invalid")
    s = Settings(_env_file=None)
    assert s.sec_user_agent.get_secret_value() == "Jane Doe jane@example.invalid"
    assert "jane@example.invalid" not in repr(s) and "jane@example.invalid" not in str(s)
