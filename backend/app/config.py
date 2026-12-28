from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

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
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_min_interval_seconds: float = 0.5
    gemini_timeout_seconds: float = 10.0
    gemini_max_output_tokens: int = 256
    gemini_thinking_level: str = "minimal"
    llm_history_max_messages: int = Field(default=6, ge=0, le=20)
    llm_history_max_chars_per_message: int = Field(default=500, ge=50, le=2000)
    estimated_input_cost_inr_per_1m: float = 25.0
    estimated_output_cost_inr_per_1m: float = 200.0
    estimated_message_cost_inr: float = 0.80

    enable_eval_hooks: bool = False
    enable_demo_mode: bool = False
    demo_use_gemini: bool = False
    demo_gemini_max_calls_per_tenant: int = Field(default=10, ge=0, le=100)
    demo_ttl_hours: int = 2
    demo_create_rate_limit_per_min: int = 5
    demo_max_active_tenants: int = 50
    demo_chat_rate_limit_per_min: int = 10
    enable_poller: bool = False
    poll_interval_seconds: int = 120
    enable_reminders: bool = True
    reminder_delay_minutes: int = 30
    handover_delay_minutes: int = 60
    worker_idle_poll_seconds: int = Field(default=1800, ge=5, le=3600)
    data_retention_days: int = 30

    max_request_body_bytes: int = 65536
    max_customer_message_chars: int = Field(default=1000, ge=100, le=4000)
    chat_rate_limit_per_min: int = 20
    chat_max_messages_per_conversation_per_day: int = Field(default=30, ge=1, le=500)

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
