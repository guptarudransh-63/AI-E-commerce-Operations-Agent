"""Application configuration backed by environment variables (Pydantic v2)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = "AI E-commerce Operations Agent"
    app_version: str = "1.0.0"
    log_level: str = "INFO"
    demo_mode: bool = True

    # Database (SQLite dev default, PostgreSQL prod)
    database_url: str = "sqlite:///./ops_control_tower.db"

    # Server
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    backend_api_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"

    # Security & RBAC
    api_access_token: str = ""
    default_user_role: Literal["viewer", "operator", "manager", "admin"] = "manager"

    # OpenAI (optional; deterministic offline fallback is used when empty)
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_timeout_seconds: int = Field(default=30, ge=5, le=120)

    # Operational thresholds
    unfulfilled_sla_hours: int = Field(default=48, ge=1, le=720)
    default_service_level_z: float = Field(default=1.65, ge=0.5, le=3.5)
    low_stock_days_threshold: int = Field(default=14, ge=1, le=180)
    critical_stock_days_threshold: int = Field(default=7, ge=1, le=90)
    target_coverage_days: int = Field(default=30, ge=7, le=180)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _clean_origins(cls, v: str) -> str:
        return v or ""

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["http://localhost:8501"]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def openai_enabled(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
