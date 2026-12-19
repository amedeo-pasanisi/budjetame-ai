from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, overridable via BUDJETAME_* environment variables or a .env file."""

    database_url: str = "postgresql+psycopg://budjetame:budjetame@localhost:5432/budjetame"

    # JWT signing
    jwt_secret: str = "dev-secret-change-me-please-32-bytes-minimum"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    # The server secret the per-Account Assistant Key is encrypted under
    # (ADR-0035, issue #126). Like the JWT secret it has a dev default and
    # must be overridden in production; losing it makes every stored key
    # unreadable and every Account re-enters theirs.
    assistant_key_secret: str = "dev-assistant-key-secret-change-me-please"

    # The Assistant's per-Account bounds (ADR-0035, issue #129), so a leaked
    # session token cannot burn a key quickly: turns per Account per hour
    # (the next one answers 429), tool steps per turn (past the cap the
    # model is asked for its written answer), seconds per turn (past the
    # budget the reply says the Assistant gave up), and the wait before
    # the one retry of a provider 429/503 that announced no delay.
    assistant_turns_per_hour: int = 30
    assistant_max_tool_steps: int = 8
    assistant_turn_seconds: float = 30.0
    assistant_retry_default_seconds: float = 5.0

    # The limits on the auth doors (`app.auth_throttle`): wrong passwords
    # per email and per address in fifteen minutes, then registrations per
    # address, reset emails per email and reset requests per address in an
    # hour. Past a limit the door answers 429 (a reset email past its own
    # limit is silently not sent).
    auth_login_failures_per_email: int = 10
    auth_login_failures_per_address: int = 100
    auth_registrations_per_address: int = 30
    auth_reset_emails_per_email: int = 3
    auth_reset_requests_per_address: int = 30

    # Google sign-in (issue #81): the OAuth client id is public (it ships to
    # the browser); empty disables the Google button.
    google_oauth_client_id: str = ""

    # Email (issue #83): password-reset links. An empty smtp_host means dev
    # posture — the email is logged, never sent.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "budjetame@localhost"
    smtp_tls: bool = True
    password_reset_expire_minutes: int = 30
    # Where the SPA lives; reset links point at it (prod: https://budjetame.de).
    public_base_url: str = "http://localhost:5173"

    # The single Account seeded at setup (override in production)
    seed_account_email: str = "admin@budjetame.dev"
    seed_account_password: str = "budjetame-dev-password"

    model_config = SettingsConfigDict(env_prefix="BUDJETAME_", env_file=".env")


settings = Settings()
