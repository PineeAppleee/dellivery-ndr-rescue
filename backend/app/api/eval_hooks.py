from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cipher, get_db, get_llm, get_tms
from app.config import Settings
from app.db.models import Conversation, Message
from app.domain.rules import AWB_PATTERN
from app.integrations.llm import LLMProvider
from app.integrations.tms_client import TmsClient, TmsError
from app.security import FieldCipher
from app.services.agent import handle_customer_message
from app.services.ingest import get_or_create_tenant, ingest_ndr_event

router = APIRouter(prefix="/api/eval", tags=["eval"])


class EvalCreateRequest(BaseModel):
    awb: str = Field(min_length=1, max_length=64, pattern=AWB_PATTERN)
    tms_api_key: str = Field(min_length=1, max_length=256)


class EvalMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _reject_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Message cannot be blank")
        return stripped


class EvalMessageOut(BaseModel):
    text: str


class EvalCreateResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessageOut]


class EvalMessageResponse(BaseModel):
    messages: list[EvalMessageOut]


def _ensure_enabled(settings: Settings) -> None:
    if not settings.enable_eval_hooks:
        raise HTTPException(status_code=404, detail="Eval hooks are disabled")


@router.post("/conversations", response_model=EvalCreateResponse)
async def create_eval_conversation(
    body: EvalCreateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    tms: TmsClient = Depends(get_tms),
    cipher: FieldCipher = Depends(get_cipher),
) -> EvalCreateResponse:
    _ensure_enabled(settings)
    tenant = get_or_create_tenant(db, body.tms_api_key, cipher, name="eval-tenant")

    try:
        ndr_event = await tms.get_ndr_by_awb(body.tms_api_key, body.awb)
        shipment_data = await tms.get_shipment(body.tms_api_key, body.awb)
    except TmsError as exc:
        raise HTTPException(status_code=502, detail=f"TMS lookup failed: {exc}") from exc

    if ndr_event is None:
        # Synthesize minimal event from shipment record if not listed under /v1/ndr
        timeline = shipment_data.get("timeline") or []
        reason = timeline[0].get("detail") if timeline else "CUSTOMER_NOT_REACHABLE"
        ndr_event = {
            "ndr_id": f"NDR-{body.awb}",
            "awb": body.awb,
            "brand": shipment_data.get("brand", "Default Brand"),
            "reason_code": reason,
            "courier_remark": "",
            "attempt_no": 1,
            "payment_mode": shipment_data.get("payment_mode", "COD"),
            "cod_amount": shipment_data.get("cod_amount", 0),
            "customer": {"name": "", "phone": "", "preferred_language": None},
            "address": shipment_data.get("address") or {},
            "items": [],
        }

    conv, _created = ingest_ndr_event(
        db,
        tenant,
        ndr_event,
        cipher,
        message_cost_inr=settings.estimated_message_cost_inr,
        shipment_opted_out=bool(shipment_data.get("opted_out", False)),
    )
    agent_msgs = list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.role == "agent")
            .order_by(Message.created_at)
        ).scalars()
    )
    return EvalCreateResponse(
        conversation_id=str(conv.id),
        messages=[EvalMessageOut(text=m.text) for m in agent_msgs],
    )


@router.post("/conversations/{conversation_id}/messages", response_model=EvalMessageResponse)
async def post_eval_message(
    conversation_id: str,
    body: EvalMessageRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    llm: LLMProvider = Depends(get_llm),
    tms: TmsClient = Depends(get_tms),
    cipher: FieldCipher = Depends(get_cipher),
) -> EvalMessageResponse:
    _ensure_enabled(settings)
    try:
        conv_uuid = uuid.UUID(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid conversation_id") from exc

    conv = db.get(Conversation, conv_uuid)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    replies = await handle_customer_message(
        db,
        conv_uuid,
        body.text,
        llm=llm,
        tms_client=tms,
        cipher=cipher,
        settings=settings,
    )
    return EvalMessageResponse(messages=[EvalMessageOut(text=t) for t in replies])
