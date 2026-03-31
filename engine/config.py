"""
engine/config.py – Centralised application configuration via pydantic-settings.

All settings can be overridden by environment variables or a .env file.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Server ────────────────────────────────────────────────────────────────
    host: str = Field("0.0.0.0", description="Bind host for uvicorn")
    port: int = Field(7860, description="Bind port for uvicorn")
    debug: bool = Field(False, description="Enable FastAPI debug mode")

    # ── Security / Limits ─────────────────────────────────────────────────────
    rate_limit_per_minute: int = Field(60, description="Requests per minute per IP")
    max_sessions: int = Field(256, description="Maximum concurrent sessions")
    max_steps: int = Field(15, description="Maximum steps per episode")

    # ── Persistence ───────────────────────────────────────────────────────────
    db_path: str = Field("data/kube_sre_sim.db", description="SQLite database path")

    # ── Logging ───────────────────────────────────────────────────────────────
    log_level: Literal["TRACE", "DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        "INFO", description="Loguru log level"
    )
    log_json: bool = Field(False, description="Emit logs as JSON (for log aggregators)")

    # ── Inference / LLM ───────────────────────────────────────────────────────
    hf_token: str = Field("", alias="HF_TOKEN", description="HuggingFace token")
    openai_api_key: str = Field("", alias="OPENAI_API_KEY")
    api_base_url: str = Field(
        "https://api.openai.com/v1",
        alias="API_BASE_URL",
        description="LLM provider base URL",
    )
    model_name: str = Field("gpt-4", alias="MODEL_NAME")
    moe_best_of_n: int = Field(3, description="Number of samples for Best-of-N MoE")

    # ── Observability ─────────────────────────────────────────────────────────
    enable_prometheus: bool = Field(True, description="Expose /metrics endpoint")

    # ── Derived helpers ───────────────────────────────────────────────────────
    @property
    def db_dir(self) -> Path:
        return Path(self.db_path).parent


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    return AppConfig()
