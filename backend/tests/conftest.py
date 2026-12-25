from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.base import Base, make_engine, make_session_factory
from app.security import FieldCipher

TEST_ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")


@pytest.fixture()
def cipher() -> FieldCipher:
    return FieldCipher(TEST_ENCRYPTION_KEY)


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    env_url = os.getenv("TEST_DATABASE_URL")
    if env_url:
        return env_url
    return f"sqlite:///{tmp_path / 'test.db'}"


@pytest.fixture()
def test_settings(db_url: str) -> Settings:
    return Settings(
        app_env="test",
        database_url=db_url,
        encryption_key=TEST_ENCRYPTION_KEY,
        session_secret="test-session-secret-0123456789abcdef",
        webhook_secret="test-webhook-secret",
        tms_base_url="https://tms.test",
        tms_rate_limit_per_min=28,
        tms_timeout_seconds=2.0,
        tms_max_retries=3,
        llm_provider="heuristic",
        enable_eval_hooks=True,
        enable_poller=False,
        enable_reminders=False,
        seed_admin_email="admin@test.example",
        seed_admin_password="admin-password",
        seed_agent_email="agent@test.example",
        seed_agent_password="agent-password",
    )


@pytest.fixture()
def session_factory(test_settings: Settings) -> Generator[sessionmaker[Session], None, None]:
    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
