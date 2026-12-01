"""Application configuration. Values are read from backend/.env or environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'learning_radar.db').as_posix()}"

    # LLM settings — the key is kept only on the backend.
    llm_provider: str = "none"
    llm_api_key: str = ""
    llm_model: str = "gemini-4-hydrogen"
    # Fallbacks tried in order while the primary model is busy/unreachable (comma-separated; empty = no fallback)
    llm_fallback_models: str = "gemini-3.8-flash,gemini-3.7-flash"
    llm_timeout_seconds: float = 60.0
    # Free tier protection
    llm_max_calls_per_run: int = 10
    llm_min_interval_seconds: float = 4.0
    # Total time allotted to AI in one analysis; if exceeded, the rest are rule-based
    llm_run_budget_seconds: float = 180.0

    frontend_origin: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
