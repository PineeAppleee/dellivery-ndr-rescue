from __future__ import annotations

import statistics
import time
import uuid
from collections import deque
from datetime import UTC, datetime

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cipher, get_db
from app.config import Settings
from app.db.models import (
    Brand,
    Conversation,
    Message,
    Shipment,
    TimelineEvent,
    TmsWrite,
    User,
)
from app.domain.types import ConversationState
from app.security import FieldCipher, sign_session, verify_password, verify_session
from app.services.demo import create_demo_workspace, reset_demo_tenant

router = APIRouter(prefix="/v1", tags=["console"])

SESSION_COOKIE = "ndr_session"
_LOGIN_LIMIT_PER_MIN = 10
_login_hits: dict[str, deque[float]] = {}
_demo_hits: dict[str, deque[float]] = {}


def _check_window_hits(store: dict[str, deque[float]], key: str, limit: int, detail: str) -> None:
    now = time.monotonic()
    cutoff = now - 60.0
    if len(store) > 5000:
        stale = [k for k, v in store.items() if not v or v[-1] <= cutoff]
        for k in stale:
            store.pop(k, None)
    dq = store.setdefault(key, deque())
    while dq and dq[0] <= cutoff:
        dq.popleft()
    if len(dq) >= limit:
        raise HTTPException(status_code=429, detail=detail)
    dq.append(now)


def _check_login_rate_limit(key: str) -> None:
    _check_window_hits(
        _login_hits, key, _LOGIN_LIMIT_PER_MIN, "Too many login attempts. Please wait."
    )


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class HumanReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _reject_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Message cannot be blank")
        return stripped


class BrandUpdateRequest(BaseModel):
    tone: str | None = Field(default=None, max_length=40)
    allowed_actions: list[str] | None = None
    languages: list[str] | None = None


def require_user(
    ndr_session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    if not ndr_session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = verify_session(ndr_session, settings.session_secret)
    if not payload or "uid" not in payload:
        raise HTTPException(status_code=401, detail="Session invalid or expired")
    try:
        uid = uuid.UUID(str(payload["uid"]))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid session user") from exc
    user = db.get(User, uid)
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="User inactive")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user


@router.post("/auth/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    _check_login_rate_limit(f"{client_ip}:{body.email.strip().lower()}")
    user = db.execute(select(User).where(User.email == body.email.lower())).scalar_one_or_none()
    if (
        user is None
        or user.role == "demo"
        or not verify_password(body.password, user.password_hash)
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = sign_session({"uid": str(user.id), "role": user.role}, settings.session_secret)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
        max_age=86400,
    )
    return {"email": user.email, "role": user.role}


@router.get("/auth/config")
def auth_config(settings: Settings = Depends(get_app_settings)) -> dict[str, bool]:
    return {"demo_enabled": settings.enable_demo_mode}


@router.post("/auth/demo")
def start_demo(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    cipher: FieldCipher = Depends(get_cipher),
) -> dict[str, object]:
    if not settings.enable_demo_mode:
        raise HTTPException(status_code=404, detail="Demo mode is disabled")
    client_ip = request.client.host if request.client else "unknown"
    _check_window_hits(
        _demo_hits,
        f"create:{client_ip}",
        settings.demo_create_rate_limit_per_min,
        "Too many demo sessions started. Please wait a minute.",
    )
    try:
        demo_user = create_demo_workspace(db, cipher, settings)
    except RuntimeError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    ttl = max(1, settings.demo_ttl_hours) * 3600
    token = sign_session(
        {"uid": str(demo_user.id), "role": demo_user.role},
        settings.session_secret,
        ttl_seconds=ttl,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
        max_age=ttl,
    )
    return {
        "id": str(demo_user.id),
        "email": demo_user.email,
        "role": demo_user.role,
        "is_demo": True,
    }


@router.post("/demo/reset")
def reset_demo(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    cipher: FieldCipher = Depends(get_cipher),
) -> dict[str, str]:
    if not settings.enable_demo_mode:
        raise HTTPException(status_code=404, detail="Demo mode is disabled")
    if user.role != "demo":
        raise HTTPException(status_code=403, detail="Demo session required")
    _check_window_hits(
        _demo_hits,
        f"reset:{user.id}",
        settings.demo_create_rate_limit_per_min,
        "Please wait before resetting demo data again.",
    )
    try:
        reset_demo_tenant(db, user, cipher, settings)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"status": "reset"}


_ALLOWED_TONES = frozenset({"warm_concise", "formal", "friendly"})
_ALLOWED_ACTIONS = frozenset({"reattempt", "address_update", "prepaid", "rto"})
_ALLOWED_LANGS = frozenset({"en", "hinglish", "hi", "ta"})


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


@router.post("/auth/logout")
def logout(response: Response, settings: Settings = Depends(get_app_settings)) -> dict[str, str]:
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
    )
    return {"status": "ok"}


@router.get("/auth/me")
def me(user: User = Depends(require_user)) -> dict[str, object]:
    return {
        "id": str(user.id),
        "email": user.email,
        "role": user.role,
        "is_demo": user.role == "demo",
    }


@router.get("/conversations")
def list_conversations(
    state: str | None = Query(default=None),
    language: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    stmt = (
        select(Conversation, Shipment, Brand)
        .join(Shipment, Conversation.shipment_id == Shipment.id)
        .outerjoin(Brand, Shipment.brand_id == Brand.id)
    )
    if user.tenant_id is not None:
        stmt = stmt.where(Conversation.tenant_id == user.tenant_id)
    if state:
        stmt = stmt.where(Conversation.state == state)
    if language:
        stmt = stmt.where(Conversation.language == language)
    if reason_code:
        stmt = stmt.where(Shipment.reason_code == reason_code)
    if brand:
        stmt = stmt.where(Brand.name == brand)
    if q:
        stmt = stmt.where(Conversation.awb.ilike(f"%{q.strip()}%"))
    rows = db.execute(stmt.order_by(Conversation.updated_at.desc()).limit(limit)).all()
    items = [
        {
            "id": str(c.id),
            "awb": c.awb,
            "ndr_id": c.ndr_id,
            "brand": b.name if b else "",
            "state": c.state,
            "language": c.language,
            "reason_code": s.reason_code,
            "cod_amount": s.cod_amount,
            "human_takeover": c.human_takeover,
            "outcome_action": c.outcome_action,
            "unresolved_reason": c.unresolved_reason,
            "chat_token": c.chat_token,
            "updated_at": c.updated_at.isoformat(),
            "created_at": c.created_at.isoformat(),
        }
        for c, s, b in rows
    ]
    return {"items": items, "count": len(items)}


@router.get("/conversations/{conversation_id}")
def get_conversation_detail(
    conversation_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid conversation_id") from exc
    conv = db.get(Conversation, cid)
    if conv is None or (user.tenant_id is not None and conv.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    shipment = db.get(Shipment, conv.shipment_id)
    brand = db.get(Brand, shipment.brand_id) if shipment and shipment.brand_id else None
    msgs = list(
        db.execute(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        ).scalars()
    )
    timeline = list(
        db.execute(
            select(TimelineEvent)
            .where(TimelineEvent.shipment_id == conv.shipment_id)
            .order_by(TimelineEvent.created_at)
        ).scalars()
    )
    writes = list(
        db.execute(
            select(TmsWrite)
            .where(TmsWrite.conversation_id == conv.id)
            .order_by(TmsWrite.created_at)
        ).scalars()
    )
    return {
        "conversation": {
            "id": str(conv.id),
            "awb": conv.awb,
            "ndr_id": conv.ndr_id,
            "brand": brand.name if brand else "",
            "state": conv.state,
            "language": conv.language,
            "human_takeover": conv.human_takeover,
            "outcome_action": conv.outcome_action,
            "unresolved_reason": conv.unresolved_reason,
            "chat_token": conv.chat_token,
            "created_at": conv.created_at.isoformat(),
            "resolved_at": conv.resolved_at.isoformat() if conv.resolved_at else None,
        },
        "shipment": {
            "reason_code": shipment.reason_code if shipment else "",
            "courier_remark": shipment.courier_remark if shipment else "",
            "attempt_no": shipment.attempt_no if shipment else 1,
            "cod_amount": shipment.cod_amount if shipment else 0,
            "status": shipment.status if shipment else "",
            "payment_mode": shipment.payment_mode if shipment else "",
            "payment_link": shipment.payment_link if shipment else None,
            "city": shipment.address_city if shipment else "",
            "pincode": shipment.address_pincode if shipment else "",
            "opted_out": shipment.opted_out if shipment else False,
        },
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "text": m.text,
                "language": m.language,
                "estimated_cost_inr": m.estimated_cost_inr,
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
        "timeline": [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "actor": e.actor,
                "detail": e.detail_json,
                "created_at": e.created_at.isoformat(),
            }
            for e in timeline
        ],
        "tms_writes": [
            {
                "id": str(w.id),
                "endpoint": w.endpoint,
                "idempotency_key": w.idempotency_key,
                "status": w.status,
                "attempts": w.attempts,
                "last_status_code": w.last_status_code,
                "last_error": w.last_error,
            }
            for w in writes
        ],
    }


def _parse_uuid(raw: str, label: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {label}") from exc


@router.post("/conversations/{conversation_id}/takeover")
def takeover_conversation(
    conversation_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv = db.get(Conversation, _parse_uuid(conversation_id, "conversation_id"))
    if conv is None or (user.tenant_id is not None and conv.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.state in (
        ConversationState.OPTED_OUT.value,
        ConversationState.CLOSED_ABUSE.value,
        ConversationState.WRITING.value,
    ):
        raise HTTPException(
            status_code=409,
            detail="Cannot take over while conversation is closed or writing to TMS",
        )
    conv.human_takeover = True
    conv.assigned_user_id = user.id
    conv.state = ConversationState.HUMAN.value
    db.add(
        TimelineEvent(
            tenant_id=conv.tenant_id,
            shipment_id=conv.shipment_id,
            conversation_id=conv.id,
            event_type="HUMAN_TAKEOVER",
            actor=user.role,
            detail_json={"user_email": user.email},
        )
    )
    db.commit()
    return {"state": conv.state, "human_takeover": conv.human_takeover}


@router.post("/conversations/{conversation_id}/release")
def release_conversation(
    conversation_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv = db.get(Conversation, _parse_uuid(conversation_id, "conversation_id"))
    if conv is None or (user.tenant_id is not None and conv.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.human_takeover = False
    conv.assigned_user_id = None
    if conv.state == ConversationState.HUMAN.value:
        conv.state = ConversationState.OPEN.value
        conv.unresolved_reason = None
    db.add(
        TimelineEvent(
            tenant_id=conv.tenant_id,
            shipment_id=conv.shipment_id,
            conversation_id=conv.id,
            event_type="HUMAN_RELEASE",
            actor=user.role,
            detail_json={"user_email": user.email},
        )
    )
    db.commit()
    return {"state": conv.state, "human_takeover": conv.human_takeover}


@router.post("/conversations/{conversation_id}/reply")
def human_reply(
    conversation_id: str,
    body: HumanReplyRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    conv = db.get(Conversation, _parse_uuid(conversation_id, "conversation_id"))
    if conv is None or (user.tenant_id is not None and conv.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    shipment = db.get(Shipment, conv.shipment_id)
    if conv.state in (ConversationState.OPTED_OUT.value, ConversationState.CLOSED_ABUSE.value) or (
        shipment and shipment.opted_out
    ):
        raise HTTPException(status_code=409, detail="Conversation is closed; messaging blocked")
    conv.human_takeover = True
    conv.assigned_user_id = user.id
    if conv.state not in (ConversationState.RESCUED.value, ConversationState.RTO.value):
        conv.state = ConversationState.HUMAN.value
    msg = Message(
        conversation_id=conv.id,
        role="human",
        text=body.text.strip(),
        language=conv.language,
        estimated_cost_inr=settings.estimated_message_cost_inr,
    )
    conv.updated_at = datetime.now(UTC)
    db.add(msg)
    db.add(
        TimelineEvent(
            tenant_id=conv.tenant_id,
            shipment_id=conv.shipment_id,
            conversation_id=conv.id,
            event_type="HUMAN_MESSAGE_SENT",
            actor=user.role,
            detail_json={},
        )
    )
    db.commit()
    return {"message_id": str(msg.id), "status": "sent"}


@router.get("/metrics")
def get_metrics(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    conv_stmt = select(Conversation)
    if user.tenant_id is not None:
        conv_stmt = conv_stmt.where(Conversation.tenant_id == user.tenant_id)
    convs = list(db.execute(conv_stmt).scalars())

    conv_ids = [c.id for c in convs]
    contacted_ids: set[uuid.UUID] = set()
    total_cost_inr = 0.0
    if conv_ids:
        contacted_ids = set(
            db.execute(
                select(Message.conversation_id)
                .where(
                    Message.conversation_id.in_(conv_ids),
                    Message.role.in_(("agent", "human")),
                )
                .distinct()
            ).scalars()
        )
        total_cost_inr = float(
            db.execute(
                select(func.coalesce(func.sum(Message.estimated_cost_inr), 0.0)).where(
                    Message.conversation_id.in_(conv_ids)
                )
            ).scalar_one()
        )

    contacted = len(contacted_ids)
    rescued = sum(1 for c in convs if c.state == ConversationState.RESCUED.value)
    rto = sum(1 for c in convs if c.state == ConversationState.RTO.value)
    opted_out = sum(1 for c in convs if c.state == ConversationState.OPTED_OUT.value)
    human = sum(1 for c in convs if c.state == ConversationState.HUMAN.value)
    resolved = rescued + rto

    durations_min = [
        (_as_utc(c.resolved_at) - _as_utc(c.created_at)).total_seconds() / 60.0
        for c in convs
        if c.resolved_at is not None
        and c.state in (ConversationState.RESCUED.value, ConversationState.RTO.value)
    ]
    median_ttr_min = round(statistics.median(durations_min), 2) if durations_min else 0.0
    cost_per_rescue = round(total_cost_inr / rescued, 2) if rescued > 0 else 0.0

    return {
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "rto": rto,
        "opted_out": opted_out,
        "human": human,
        "rescued_pct_of_resolved": round((rescued / resolved) * 100, 1) if resolved else 0.0,
        "rescued_pct_of_contacted": round((rescued / contacted) * 100, 1) if contacted else 0.0,
        "median_time_to_resolve_minutes": median_ttr_min,
        "total_estimated_cost_inr": round(total_cost_inr, 2),
        "estimated_cost_per_rescue_inr": cost_per_rescue,
        "cost_target_inr": 10.0,
    }


@router.get("/brands")
def list_brands(
    user: User = Depends(require_user), db: Session = Depends(get_db)
) -> list[dict[str, object]]:
    stmt = select(Brand)
    if user.tenant_id is not None:
        stmt = stmt.where(Brand.tenant_id == user.tenant_id)
    brands = list(db.execute(stmt.order_by(Brand.name)).scalars())
    return [
        {
            "id": str(b.id),
            "name": b.name,
            "tone": b.tone,
            "allowed_actions": b.allowed_actions,
            "languages": b.languages,
        }
        for b in brands
    ]


@router.patch("/brands/{brand_id}")
def update_brand(
    brand_id: str,
    body: BrandUpdateRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    brand = db.get(Brand, _parse_uuid(brand_id, "brand_id"))
    if brand is None or (user.tenant_id is not None and brand.tenant_id != user.tenant_id):
        raise HTTPException(status_code=404, detail="Brand not found")
    if body.tone is not None:
        if body.tone not in _ALLOWED_TONES:
            raise HTTPException(status_code=400, detail="Invalid tone")
        brand.tone = body.tone
    if body.allowed_actions is not None:
        if not body.allowed_actions:
            raise HTTPException(status_code=400, detail="At least one allowed action is required")
        invalid_actions = set(body.allowed_actions) - _ALLOWED_ACTIONS
        if invalid_actions:
            raise HTTPException(
                status_code=400, detail=f"Invalid actions: {sorted(invalid_actions)}"
            )
        brand.allowed_actions = list(dict.fromkeys(body.allowed_actions))
    if body.languages is not None:
        if not body.languages:
            raise HTTPException(status_code=400, detail="At least one language is required")
        invalid_langs = set(body.languages) - _ALLOWED_LANGS
        if invalid_langs:
            raise HTTPException(
                status_code=400, detail=f"Invalid languages: {sorted(invalid_langs)}"
            )
        brand.languages = list(dict.fromkeys(body.languages))
    db.commit()
    return {
        "id": str(brand.id),
        "name": brand.name,
        "tone": brand.tone,
        "allowed_actions": brand.allowed_actions,
        "languages": brand.languages,
    }
