from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.integrations.llm import LLMProvider
from app.integrations.tms_client import TmsClient
from app.security import FieldCipher


def get_db(request: Request) -> Generator[Session, None, None]:
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_tms(request: Request) -> TmsClient:
    return request.app.state.tms_client


def get_llm(request: Request) -> LLMProvider:
    return request.app.state.llm


def get_cipher(request: Request) -> FieldCipher:
    return request.app.state.cipher
