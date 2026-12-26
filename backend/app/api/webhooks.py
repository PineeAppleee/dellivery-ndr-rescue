from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cipher, get_db
from app.config import Settings
from app.db.models import Tenant
from app.domain.rules import is_valid_awb
from app.security import FieldCipher
from app.services.ingest import get_or_create_tenant, ingest_ndr_event

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/tms")
def tms_webhook(
    payload: dict[str, Any],
    token_q: str | None = Query(default=None, alias="token"),
    x_webhook_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    cipher: FieldCipher = Depends(get_cipher),
) -> dict[str, object]:
    supplied = x_webhook_token or token_q or ""
    if not settings.webhook_secret or not hmac.compare_digest(supplied, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook token")

    event = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(event, dict) or not event.get("awb") or not event.get("ndr_id"):
        raise HTTPException(status_code=400, detail="Missing awb or ndr_id")
    if not is_valid_awb(str(event["awb"])):
        raise HTTPException(status_code=400, detail="Invalid awb format")

    tenant = None
    if settings.default_tms_api_key:
        tenant = get_or_create_tenant(
            db, settings.default_tms_api_key, cipher, name=settings.default_tenant_name
        )
    else:
        tenant = db.execute(select(Tenant).order_by(Tenant.created_at)).scalars().first()
    if tenant is None:
        raise HTTPException(status_code=409, detail="No tenant configured")

    conv, created = ingest_ndr_event(
        db,
        tenant,
        event,
        cipher,
        message_cost_inr=settings.estimated_message_cost_inr,
    )
    return {"conversation_id": str(conv.id), "duplicate": not created}
