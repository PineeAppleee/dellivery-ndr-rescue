from __future__ import annotations

import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cipher, get_db, get_llm, get_tms
from app.config import Settings
from app.db.models import Conversation, Message, Shipment
from app.integrations.llm import LLMProvider
from app.integrations.tms_client import TmsClient
from app.security import FieldCipher
from app.services.agent import handle_customer_message

router = APIRouter(prefix="/v1/chat", tags=["chat"])

_chat_hits: dict[str, deque[float]] = {}


def _check_chat_rate_limit(token: str, limit_per_min: int) -> None:
    now = time.monotonic()
    cutoff = now - 60.0
    if len(_chat_hits) > 5000:
        stale = [k for k, v in _chat_hits.items() if not v or v[-1] <= cutoff]
        for k in stale:
            _chat_hits.pop(k, None)
    dq = _chat_hits.setdefault(token, deque())
    while dq and dq[0] <= cutoff:
        dq.popleft()
    if len(dq) >= limit_per_min:
        raise HTTPException(status_code=429, detail="Too many messages. Please slow down.")
    dq.append(now)


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/{chat_token}")
def get_chat(chat_token: str, db: Session = Depends(get_db)) -> dict[str, object]:
    conv = db.execute(
        select(Conversation).where(Conversation.chat_token == chat_token)
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat link not found")
    shipment = db.get(Shipment, conv.shipment_id)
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
        "cod_amount": shipment.cod_amount if shipment else 0,
        "reason_code": shipment.reason_code if shipment else "",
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


@router.post("/{chat_token}")
async def send_chat_message(
    chat_token: str,
    body: ChatMessageIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMProvider = Depends(get_llm),
    tms: TmsClient = Depends(get_tms),
    cipher: FieldCipher = Depends(get_cipher),
) -> dict[str, object]:
    _check_chat_rate_limit(chat_token, settings.chat_rate_limit_per_min)
    conv = db.execute(
        select(Conversation).where(Conversation.chat_token == chat_token)
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat link not found")

    replies = await handle_customer_message(
        db,
        conv.id,
        body.text,
        llm=llm,
        tms_client=tms,
        cipher=cipher,
        settings=settings,
    )
    db.refresh(conv)
    return {"state": conv.state, "replies": replies}
