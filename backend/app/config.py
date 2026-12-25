from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://ndr:ndr@localhost:5432/ndr_rescue"

    encryption_key: str = ""
    session_secret: str = "dev-session-secret-change-me-32chars"
    webhook_secret: str = "dev-webhook-secret"

    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_rate_limit_per_min: int = Field(default=28, ge=1, le=30)
    tms_timeout_seconds: float = 15.0
    tms_max_retries: int = 4
    default_tms_api_key: str = ""
    default_tenant_name: str = "dellivery-pilot"

    llm_provider: Literal["gemini", "heuristic"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_min_interval_seconds: float = 0.5
    gemini_timeout_seconds: float = 20.0
    estimated_input_cost_inr_per_1m: float = 25.0
    estimated_output_cost_inr_per_1m: float = 200.0
    estimated_message_cost_inr: float = 0.80

    enable_eval_hooks: bool = False
    enable_poller: bool = False
    poll_interval_seconds: int = 120
    enable_reminders: bool = True
    reminder_delay_minutes: int = 30
    handover_delay_minutes: int = 60
    data_retention_days: int = 30

    max_request_body_bytes: int = 65536
    chat_rate_limit_per_min: int = 20

    seed_admin_email: str = "admin@dellivery.example"
    seed_admin_password: str = "change-me-admin"
    seed_agent_email: str = "agent@dellivery.example"
    seed_agent_password: str = "change-me-agent"

    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
