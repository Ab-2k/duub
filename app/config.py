"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()


class Settings(BaseModel):
    """Typed runtime settings.

    Keeping all limits, model names, and storage paths in one object makes
    testing easy (we can instantiate Settings with a temp SQLite path) and
    keeps secrets out of code.
    """

    app_env: str = Field(default="development")
    public_base_url: str = Field(default="http://127.0.0.1:8000")

    llm_provider: str = Field(default="gemini")
    gemini_api_key: str = Field(default="")
    gemini_profiler_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_generator_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_verifier_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_fallback_models: list[str] = Field(
        default_factory=lambda: ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"]
    )

    data_dir: Path = Field(default=Path("./data"))
    database_path: Path = Field(default=Path("./data/duub.sqlite3"))
    log_file_path: Path = Field(default=Path("./data/app.log"))
    turso_database_url: str = Field(default="")
    turso_auth_token: str = Field(default="")

    planner_mode: str = Field(default="planner")  # "planner" | "random"
    max_retries: int = Field(default=2, ge=0, le=5)

    rate_limit_enabled: bool = Field(default=False)
    rate_limit_short_count: int = Field(default=5, ge=1)
    rate_limit_short_window_seconds: int = Field(default=600, ge=10)
    rate_limit_daily_ip: int = Field(default=20, ge=1)
    rate_limit_daily_global: int = Field(default=200, ge=1)
    ip_hash_salt: str = Field(default="dev-salt-change-in-production")

    def model_for_role(self, role: str) -> str:
        """Return the configured model name for a pipeline stage."""
        role_map = {
            "profiler": self.gemini_profiler_model,
            "generator": self.gemini_generator_model,
            "verifier": self.gemini_verifier_model,
        }
        return role_map.get(role, self.gemini_generator_model)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once from environment variables."""
    data_dir = Path(os.getenv("DATA_DIR", "./data"))
    raw_fallbacks = os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.1-flash-lite,gemini-flash-lite-latest",
    )
    fallback_models = [m.strip() for m in raw_fallbacks.split(",") if m.strip()]
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_profiler_model=os.getenv("GEMINI_PROFILER_MODEL", "gemini-3.5-flash-lite"),
        gemini_generator_model=os.getenv("GEMINI_GENERATOR_MODEL", "gemini-3.5-flash-lite"),
        gemini_verifier_model=os.getenv("GEMINI_VERIFIER_MODEL", "gemini-3.5-flash-lite"),
        gemini_fallback_models=fallback_models,
        data_dir=data_dir,
        database_path=Path(os.getenv("DATABASE_PATH", str(data_dir / "duub.sqlite3"))),
        log_file_path=Path(os.getenv("LOG_FILE_PATH", str(data_dir / "app.log"))),
        turso_database_url=os.getenv("TURSO_DATABASE_URL", "").strip(),
        turso_auth_token=os.getenv("TURSO_AUTH_TOKEN", "").strip(),
        planner_mode=os.getenv("PLANNER_MODE", "planner").lower(),
        max_retries=int(os.getenv("MAX_RETRIES", "2")),
        rate_limit_enabled=os.getenv("RATE_LIMIT_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on"),
        rate_limit_short_count=int(os.getenv("RATE_LIMIT_SHORT_COUNT", "5")),
        rate_limit_short_window_seconds=int(os.getenv("RATE_LIMIT_SHORT_WINDOW_SECONDS", "600")),
        rate_limit_daily_ip=int(os.getenv("RATE_LIMIT_DAILY_IP", "20")),
        rate_limit_daily_global=int(os.getenv("RATE_LIMIT_DAILY_GLOBAL", "200")),
        ip_hash_salt=os.getenv("IP_HASH_SALT", "dev-salt-change-in-production"),
    )


def configure_logging(settings: Settings) -> None:
    """Log to stdout (for platform log streams) and a rotating file on disk."""
    settings.log_file_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if getattr(root, "_duub_configured", False):
        return

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        settings.log_file_path,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    root.addHandler(stream_handler)
    root.addHandler(file_handler)
    root._duub_configured = True  # type: ignore[attr-defined]
