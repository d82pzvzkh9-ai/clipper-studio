"""Application configuration.

All secrets come from environment variables (or a `.env` file in development).
Nothing secret is ever hard-coded or stored in the database in plain text.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- runtime ---------------------------------------------------------------
    environment: str = Field("development", description="development | test | production")
    database_url: str = "postgresql+psycopg://postgres@localhost:5432/clipper"
    api_base_url: str = "http://localhost:8000"
    web_base_url: str = "http://localhost:3000"
    cors_origins: list[str] = ["http://localhost:3000"]
    # Single-user dashboard protection. Required in production.
    # Machine-to-machine bearer token (scripts, n8n). Also signs dashboard sessions unless SESSION_SECRET is set.
    admin_token: str | None = None
    # Dashboard sign-in: either a pbkdf2 hash (preferred, `python -m app.security hash-password`) or a plain password.
    admin_password_hash: str | None = None
    admin_password: str | None = None
    session_secret: str | None = None
    session_hours: int = 72
    # Fernet key used to encrypt OAuth tokens at rest. Required in production.
    encryption_key: str | None = None

    # --- storage ---------------------------------------------------------------
    storage_backend: str = "local"  # local | s3
    storage_root: Path = Path("./data/storage")
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    work_dir: Path = Path("./data/work")

    # --- AI --------------------------------------------------------------------
    anthropic_api_key: str | None = None
    # Strongest model: final ranking, QC, compliance judgements.
    claude_model: str = "claude-opus-5-5"
    # Cheaper model: scanning transcript chunks, captions.
    claude_fast_model: str = "claude-sonnet-5-5"
    openai_api_key: str | None = None
    transcription_provider: str = "openai"  # openai | local
    local_whisper_model: str = "large-v3-turbo"
    burn_in_disclosure: bool = Field(False, description="Also burn the ad disclosure into the video (default: caption only)")
    # Optional OpenCV YuNet face model (.onnx). Falls back to Haar cascades.
    face_model_path: str | None = None

    # --- cost control ----------------------------------------------------------
    default_campaign_budget_usd: float = 25.0

    # --- worker ----------------------------------------------------------------
    worker_concurrency: int = 2
    job_lease_seconds: int = 900
    job_poll_interval: float = 2.0

    # --- social platforms --------------------------------------------------------
    tiktok_client_key: str | None = None
    tiktok_client_secret: str | None = None
    meta_app_id: str | None = None
    meta_app_secret: str | None = None
    instagram_graph_host: str = "graph.instagram.com"  # Instagram Login; or graph.facebook.com
    instagram_api_version: str = "v24.0"
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Public HTTPS base where Instagram can fetch rendered videos (signed URLs).
    public_media_base_url: str | None = None

    # --- notifications -----------------------------------------------------------
    notify_webhook_url: str | None = None  # e.g. an n8n / Slack webhook
    # Autopilot phone alerts: approve clips, post handoffs and Clip Army reminders via a Telegram bot.
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None  # only this chat may approve; get it with /start (see docs/automation)
    cliparmy_url: str = "https://cliparmy.nl"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.admin_token or self.admin_password_hash or self.admin_password)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_dev(self) -> bool:
        return self.environment in {"development", "test"}


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production:
        missing = [n for n in ("admin_token", "encryption_key") if not getattr(s, n)]
        if not (s.admin_password_hash or s.admin_password):
            missing.append("admin_password_hash")
        if missing:
            raise RuntimeError(f"Missing required production settings: {', '.join(missing)}")
    return s
