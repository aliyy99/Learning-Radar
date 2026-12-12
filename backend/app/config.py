from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'learning_radar.db').as_posix()}"
    answer_sheet_dir: str = str(BACKEND_DIR / "data" / "answer_sheets")

    frontend_origin: str = "http://localhost:5173"

    ollama_url: str = "http://localhost:11434"
    # Empty turns the handwriting model off; photos are then read with OCR only.
    handwriting_model: str = "gemma3:4b"
    # Loading the model takes ~15 s, so by default it stays in memory ("-1"); e.g. "30m" frees the RAM sooner.
    handwriting_keep_alive: str = "-1"
    handwriting_timeout_seconds: float = 120
    # Solutions OCR reads with less confidence than this are read again by the handwriting model (~45 s each on CPU).
    handwriting_fallback_confidence: float = 0.85

    # Solves questions that came without an answer, checks every answer and groups the mistakes; analysis needs it.
    # Free-tier requests may be used by Google to improve its products.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"
    gemini_fallback_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: float = 180


@lru_cache
def get_settings() -> Settings:
    return Settings()
