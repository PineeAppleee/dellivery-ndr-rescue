from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.security import hash_password


def seed_default_users(session: Session, settings: Settings) -> None:
    for email, password, role in (
        (settings.seed_admin_email, settings.seed_admin_password, "admin"),
        (settings.seed_agent_email, settings.seed_agent_password, "agent"),
    ):
        if not email or not password:
            continue
        existing = session.execute(
            select(User).where(User.email == email.lower())
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                User(
                    email=email.lower(),
                    password_hash=hash_password(password),
                    role=role,
                    active=True,
                )
            )
    session.commit()
