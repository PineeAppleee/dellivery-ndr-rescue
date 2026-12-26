from __future__ import annotations

import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cipher, get_db, get_llm, get_tms
from app.config import Settings
from app.db.models import Brand, Conversation, Message, Shipment, Tenant
from app.domain.types import Language
from app.integrations.llm import HeuristicProvider, LLMProvider, SmartHybridProvider
from app.integrations.tms_client import TmsClient
from app.security import FieldCipher
from app.services.agent import handle_customer_message, switch_conversation_language
from app.services.demo import DemoTmsSimulator, is_demo_tenant

router = APIRouter(prefix="/v1/chat", tags=["chat"])

_chat_hits: dict[str, deque[float]] = {}
_ip_hits: dict[str, deque[float]] = {}
_demo_gemini_calls: dict[str, int] = {}


def _demo_gemini_allowed(tenant_key: str, max_calls: int) -> bool:
    if max_calls <= 0:
        return False
    if len(_demo_gemini_calls) > 5000:
        _demo_gemini_calls.clear()
    return _demo_gemini_calls.get(tenant_key, 0) < max_calls


def _record_demo_gemini_call(tenant_key: str) -> None:
    _demo_gemini_calls[tenant_key] = _demo_gemini_calls.get(tenant_key, 0) + 1


def _check_window_limit(
    store: dict[str, deque[float]], key: str, limit_per_min: int, detail: str
) -> None:
    now = time.monotonic()
    cutoff = now - 60.0
    if len(store) > 5000:
        stale = [k for k, v in store.items() if not v or v[-1] <= cutoff]
        for k in stale:
            store.pop(k, None)
    dq = store.setdefault(key, deque())
    while dq and dq[0] <= cutoff:
        dq.popleft()
    if len(dq) >= limit_per_min:
        raise HTTPException(status_code=429, detail=detail)
    dq.append(now)


def _check_chat_rate_limit(token: str, limit_per_min: int) -> None:
    _check_window_limit(_chat_hits, token, limit_per_min, "Too many messages. Please slow down.")


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def _reject_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Message cannot be blank")
        return stripped


class ChatLanguageIn(BaseModel):
    language: Language


@router.get("/{chat_token}")
def get_chat(chat_token: str, db: Session = Depends(get_db)) -> dict[str, object]:
    conv = db.execute(
        select(Conversation).where(Conversation.chat_token == chat_token)
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat link not found")
    shipment = db.get(Shipment, conv.shipment_id)
    tenant = db.get(Tenant, conv.tenant_id)
    brand = db.get(Brand, shipment.brand_id) if shipment and shipment.brand_id else None
    msgs = list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.role != "system")
            .order_by(Message.created_at)
        ).scalars()
    )
    return {
        "awb": conv.awb,
        "state": conv.state,
        "language": conv.language,
        "allowed_languages": brand.languages if brand else ["en", "hinglish", "hi", "ta"],
        "cod_amount": shipment.cod_amount if shipment else 0,
        "reason_code": shipment.reason_code if shipment else "",
        "is_demo": is_demo_tenant(tenant),
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "text": m.text,
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.post("/{chat_token}/language")
def change_chat_language(
    chat_token: str,
    body: ChatLanguageIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    client_ip = request.client.host if request.client else "unknown"
    _check_window_limit(
        _ip_hits,
        client_ip,
        settings.chat_rate_limit_per_min * 3,
        "Too many messages. Please slow down.",
    )
    conv = db.execute(
        select(Conversation).where(Conversation.chat_token == chat_token)
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat link not found")
    tenant = db.get(Tenant, conv.tenant_id)
    per_token_limit = (
        settings.demo_chat_rate_limit_per_min
        if is_demo_tenant(tenant)
        else settings.chat_rate_limit_per_min
    )
    _check_chat_rate_limit(chat_token, per_token_limit)
    try:
        reply = switch_conversation_language(db, conv.id, body.language, settings=settings)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.refresh(conv)
    return {"language": conv.language, "state": conv.state, "replies": [reply]}


@router.post("/{chat_token}")
async def send_chat_message(
    chat_token: str,
    body: ChatMessageIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMProvider = Depends(get_llm),
    tms: TmsClient = Depends(get_tms),
    cipher: FieldCipher = Depends(get_cipher),
) -> dict[str, object]:
    client_ip = request.client.host if request.client else "unknown"
    _check_window_limit(
        _ip_hits,
        client_ip,
        settings.chat_rate_limit_per_min * 3,
        "Too many messages. Please slow down.",
    )
    if len(body.text) > settings.max_customer_message_chars:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Message is too long (maximum {settings.max_customer_message_chars} characters)."
            ),
        )
    conv = db.execute(
        select(Conversation).where(Conversation.chat_token == chat_token)
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat link not found")
    tenant = db.get(Tenant, conv.tenant_id)
    demo_mode = is_demo_tenant(tenant)
    per_token_limit = (
        settings.demo_chat_rate_limit_per_min if demo_mode else settings.chat_rate_limit_per_min
    )
    _check_chat_rate_limit(chat_token, per_token_limit)

    if demo_mode:
        if settings.demo_use_gemini and not isinstance(llm, HeuristicProvider):
            tenant_key = str(conv.tenant_id)
            effective_llm: LLMProvider = SmartHybridProvider(
                primary=llm,
                heuristic=HeuristicProvider(),
                can_call_primary=lambda: _demo_gemini_allowed(
                    tenant_key, settings.demo_gemini_max_calls_per_tenant
                ),
                on_primary_call=lambda: _record_demo_gemini_call(tenant_key),
            )
        else:
            effective_llm = HeuristicProvider()
    else:
        effective_llm = llm
    effective_tms: TmsClient = DemoTmsSimulator() if demo_mode else tms  # type: ignore[assignment]

    try:
        replies = await handle_customer_message(
            db,
            conv.id,
            body.text,
            llm=effective_llm,
            tms_client=effective_tms,
            cipher=cipher,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.refresh(conv)
    return {"state": conv.state, "replies": replies}
