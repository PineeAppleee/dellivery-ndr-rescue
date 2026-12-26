from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Brand,
    Conversation,
    Job,
    Message,
    OptOut,
    Outcome,
    Shipment,
    Tenant,
    TimelineEvent,
    TmsWrite,
    User,
)
from app.domain.rules import is_valid_pincode_format, today_ist
from app.domain.types import ActionType, ConversationState
from app.security import FieldCipher, hash_password, hash_phone, hash_secret

DEMO_TENANT_PREFIX = "demo-"


def is_demo_tenant(tenant: Tenant | None) -> bool:
    return tenant is not None and tenant.name.startswith(DEMO_TENANT_PREFIX)


class DemoTmsSimulator:
    """In-memory TMS stand-in strictly for isolated demo workspaces (zero external calls)."""

    async def check_pincode(self, _api_key: str, pincode: str) -> dict[str, Any]:
        pin = (pincode or "").strip()
        if not is_valid_pincode_format(pin):
            return {"pincode": pin, "valid": False, "serviceable": False}
        if pin == "999999" or pin.startswith("0"):
            return {"pincode": pin, "valid": True, "serviceable": False}
        return {"pincode": pin, "valid": True, "serviceable": True}

    async def execute_write(
        self,
        _api_key: str,
        *,
        method: str,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        _ = (method, idempotency_key)
        awb = endpoint.split("/")[3] if len(endpoint.split("/")) > 3 else "DLVDEMO"
        if endpoint.endswith("/reattempt"):
            return {
                "awb": awb,
                "status": "REATTEMPT_SCHEDULED",
                "next_attempt": {"date": payload.get("date"), "slot": payload.get("slot")},
                "demo": True,
            }
        if endpoint.endswith("/address"):
            return {
                "awb": awb,
                "status": "NDR",
                "address": payload,
                "demo": True,
            }
        if endpoint.endswith("/payment-mode"):
            return {
                "awb": awb,
                "status": "NDR",
                "payment_mode": "PREPAID_PENDING",
                "payment_link": f"https://demo-pay.dellivery.example/{awb}",
                "demo": True,
            }
        if endpoint.endswith("/rto"):
            return {"awb": awb, "status": "RTO_CONFIRMED", "demo": True}
        if endpoint.endswith("/opt-out"):
            return {"awb": awb, "status": "NDR", "opted_out": True, "demo": True}
        return {"awb": awb, "status": "NDR", "demo": True}


def _next_valid_date_iso(offset: int = 1) -> str:
    d = today_ist() + timedelta(days=offset)
    if d.weekday() == 6:
        d = d + timedelta(days=1)
    return d.isoformat()


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _delete_tenant_data(session: Session, tenant_id: uuid.UUID, *, include_tenant: bool) -> None:
    conv_ids = list(
        session.execute(
            select(Conversation.id).where(Conversation.tenant_id == tenant_id)
        ).scalars()
    )
    if conv_ids:
        session.execute(delete(Message).where(Message.conversation_id.in_(conv_ids)))
    session.execute(delete(TimelineEvent).where(TimelineEvent.tenant_id == tenant_id))
    session.execute(delete(TmsWrite).where(TmsWrite.tenant_id == tenant_id))
    session.execute(delete(Outcome).where(Outcome.tenant_id == tenant_id))
    session.execute(delete(Conversation).where(Conversation.tenant_id == tenant_id))
    session.execute(delete(Shipment).where(Shipment.tenant_id == tenant_id))
    session.execute(delete(OptOut).where(OptOut.tenant_id == tenant_id))
    session.execute(delete(Job).where(Job.tenant_id == tenant_id))
    session.execute(delete(Brand).where(Brand.tenant_id == tenant_id))
    if include_tenant:
        session.execute(delete(User).where(User.tenant_id == tenant_id))
        session.execute(delete(Tenant).where(Tenant.id == tenant_id))


def cleanup_expired_demo_tenants(session: Session, ttl_hours: int) -> int:
    cutoff = _utcnow() - timedelta(hours=ttl_hours + 1)
    expired_ids = list(
        session.execute(
            select(Tenant.id).where(
                Tenant.name.like(f"{DEMO_TENANT_PREFIX}%"),
                Tenant.created_at < cutoff,
            )
        ).scalars()
    )
    for tid in expired_ids:
        _delete_tenant_data(session, tid, include_tenant=True)
    if expired_ids:
        session.commit()
    return len(expired_ids)


def seed_demo_data(
    session: Session, tenant: Tenant, cipher: FieldCipher, settings: Settings
) -> None:
    now = _utcnow()
    next_date = _next_valid_date_iso(1)
    msg_cost = settings.estimated_message_cost_inr

    brands: dict[str, Brand] = {}
    for bname, tone in (
        ("boAt", "warm_concise"),
        ("Snitch", "friendly"),
        ("Plum", "warm_concise"),
        ("Bewakoof", "friendly"),
    ):
        b = Brand(
            tenant_id=tenant.id,
            name=bname,
            tone=tone,
            allowed_actions=["reattempt", "address_update", "prepaid", "rto"],
            languages=["en", "hinglish", "hi", "ta"],
        )
        session.add(b)
        brands[bname] = b
    session.flush()

    def add_case(
        *,
        awb: str,
        ndr_id: str,
        brand_name: str,
        reason_code: str,
        remark: str,
        cod: int,
        city: str,
        pincode: str,
        lang: str,
        state: ConversationState,
        minutes_ago: int,
        messages: list[tuple[str, str, float]],
        timeline: list[tuple[str, str, dict[str, Any]]],
        pending_action: dict[str, Any] | None = None,
        outcome_action: str | None = None,
        unresolved_reason: str | None = None,
        shipment_status: str = "NDR",
        payment_mode: str = "COD",
        payment_link: str | None = None,
        opted_out: bool = False,
        resolved: bool = False,
        tms_write: dict[str, Any] | None = None,
    ) -> None:
        created_at = now - timedelta(minutes=minutes_ago)
        fake_phone = f"90000{abs(hash(awb)) % 100000:05d}"
        phone_h = hash_phone(fake_phone)
        sh = Shipment(
            tenant_id=tenant.id,
            brand_id=brands[brand_name].id,
            awb=awb,
            ndr_id=ndr_id,
            reason_code=reason_code,
            courier_remark=remark,
            attempt_no=1,
            attempted_at=created_at - timedelta(minutes=10),
            payment_mode=payment_mode,
            cod_amount=cod,
            status=shipment_status,
            customer_name_encrypted=cipher.encrypt("Demo Customer"),
            customer_phone_encrypted=cipher.encrypt(fake_phone),
            customer_phone_hash=phone_h,
            preferred_language=None if lang == "hinglish" else lang,
            address_line1_encrypted=cipher.encrypt("Demo Street 12"),
            address_city=city,
            address_pincode=pincode,
            items_json=[{"sku": "DEMO-1", "name": "Demo Item", "qty": 1}],
            payment_link=payment_link,
            opted_out=opted_out,
            created_at=created_at,
            updated_at=now - timedelta(minutes=max(1, minutes_ago - 5)),
        )
        session.add(sh)
        session.flush()

        conv = Conversation(
            tenant_id=tenant.id,
            shipment_id=sh.id,
            awb=awb,
            ndr_id=ndr_id,
            chat_token=secrets.token_urlsafe(24),
            state=state.value,
            language=lang,
            pending_action_json=pending_action,
            outcome_action=outcome_action,
            unresolved_reason=unresolved_reason,
            resolved_at=(created_at + timedelta(minutes=8)) if resolved else None,
            created_at=created_at,
            updated_at=now - timedelta(minutes=max(1, minutes_ago - 8)),
        )
        session.add(conv)
        session.flush()

        for i, (role, text, cost) in enumerate(messages):
            session.add(
                Message(
                    conversation_id=conv.id,
                    role=role,
                    text=text,
                    language=lang,
                    estimated_cost_inr=cost,
                    created_at=created_at + timedelta(minutes=i * 2),
                )
            )
        for i, (ev_type, actor, detail) in enumerate(timeline):
            session.add(
                TimelineEvent(
                    tenant_id=tenant.id,
                    shipment_id=sh.id,
                    conversation_id=conv.id,
                    event_type=ev_type,
                    actor=actor,
                    detail_json=detail,
                    created_at=created_at + timedelta(minutes=i * 2),
                )
            )
        if opted_out:
            session.add(
                OptOut(
                    tenant_id=tenant.id,
                    phone_hash=phone_h,
                    source_awb=awb,
                    reason="customer_stop",
                    created_at=created_at + timedelta(minutes=3),
                )
            )
        if tms_write is not None:
            oc = Outcome(
                conversation_id=conv.id,
                tenant_id=tenant.id,
                shipment_id=sh.id,
                action_type=str(tms_write["action"]),
                payload_json=dict(tms_write["payload"]),
                status=str(tms_write["outcome_status"]),
                confirmed_at=created_at + timedelta(minutes=5),
                created_at=created_at + timedelta(minutes=5),
            )
            session.add(oc)
            session.flush()
            session.add(
                TmsWrite(
                    outcome_id=oc.id,
                    tenant_id=tenant.id,
                    conversation_id=conv.id,
                    awb=awb,
                    endpoint=str(tms_write["endpoint"]),
                    method="POST",
                    payload_json=dict(tms_write["payload"]),
                    idempotency_key=f"ndr-{oc.id}",
                    status=str(tms_write["write_status"]),
                    attempts=int(tms_write["attempts"]),
                    last_status_code=tms_write.get("http_code"),
                    last_error=tms_write.get("last_error"),
                    response_json=tms_write.get("response_json"),
                    next_retry_at=now,
                    created_at=created_at + timedelta(minutes=5),
                    updated_at=created_at + timedelta(minutes=6),
                )
            )

    # 1. Hinglish reattempt waiting for confirmation (open chat -> reply "Haan sahi hai"!)
    add_case(
        awb="DLVDEMO100001",
        ndr_id="NDRDEMO001",
        brand_name="Bewakoof",
        reason_code="CUSTOMER_NOT_REACHABLE",
        remark="[DEMO] Phone switched off, no answer at door",
        cod=699,
        city="Mumbai",
        pincode="400021",
        lang="hinglish",
        state=ConversationState.AWAITING_CONFIRMATION,
        minutes_ago=24,
        pending_action={
            "action": ActionType.REATTEMPT.value,
            "payload": {"date": next_date, "slot": "morning", "note": "DEMO confirmed via chat"},
        },
        messages=[
            (
                "agent",
                "[DEMO] Hi! Aapke Bewakoof COD order (Rs 699, AWB DLVDEMO100001) ki delivery miss ho gayi. Preferred date aur slot batayein. Reply STOP to opt out.",
                msg_cost,
            ),
            ("customer", "Main ghar pe nahi tha, kal subah theek hai", 0.0),
            (
                "agent",
                f"Confirm karein: delivery {next_date} (morning slot) ke liye reschedule karein? Haan likhein.",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "CUSTOMER_NOT_REACHABLE"}),
            ("OUTREACH_SENT", "agent", {"language": "hinglish"}),
        ],
    )

    # 2. Address issue with rejected 5-digit typo & preserved draft (open chat -> reply "411021")
    add_case(
        awb="DLVDEMO100002",
        ndr_id="NDRDEMO002",
        brand_name="Snitch",
        reason_code="ADDRESS_ISSUE",
        remark="[DEMO] Pincode mismatch",
        cod=1149,
        city="Pune",
        pincode="411011",
        lang="hinglish",
        state=ConversationState.OPEN,
        minutes_ago=32,
        pending_action={
            "draft_address": {
                "line1": "Flat 302, Shanti Apartments, Sector 21",
                "landmark": "SBI ATM",
            }
        },
        messages=[
            (
                "agent",
                "[DEMO] Hi! Aapka Snitch COD order (Rs 1149, AWB DLVDEMO100002) address issue ki wajah se deliver nahi ho paaya. Please poora address, landmark aur 6-digit pincode bhej dein.",
                msg_cost,
            ),
            (
                "customer",
                "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
                0.0,
            ),
            (
                "agent",
                "Pincode '41102' valid nahi hai. Please sahi 6-digit pincode bhej dein.",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "ADDRESS_ISSUE"}),
            ("OUTREACH_SENT", "agent", {"language": "hinglish"}),
            ("PINCODE_REJECTED_FORMAT", "system", {"pincode_len": 5}),
        ],
    )

    # 3. Rescued prepaid switch with succeeded idempotent TMS write & payment link
    add_case(
        awb="DLVDEMO100003",
        ndr_id="NDRDEMO003",
        brand_name="boAt",
        reason_code="COD_NOT_READY",
        remark="[DEMO] Customer did not have cash",
        cod=949,
        city="Delhi",
        pincode="110016",
        lang="hi",
        state=ConversationState.RESCUED,
        minutes_ago=50,
        outcome_action="prepaid",
        shipment_status="NDR",
        payment_mode="PREPAID_PENDING",
        payment_link="https://demo-pay.dellivery.example/DLVDEMO100003",
        resolved=True,
        messages=[
            (
                "agent",
                "[DEMO] नमस्ते! नकद तैयार न होने के कारण आपका boAt COD ऑर्डर (₹949, AWB DLVDEMO100003) डिलीवर नहीं हो पाया। क्या आप ऑनलाइन प्रीपेड भुगतान करना चाहते हैं?",
                msg_cost,
            ),
            ("customer", "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", 0.0),
            (
                "agent",
                "कृपया पुष्टि करें: इस COD ऑर्डर को ऑनलाइन प्रीपेड भुगतान में बदलें? पुष्टि के लिए 'हाँ' लिखें।",
                msg_cost,
            ),
            ("customer", "हाँ, सही है", 0.0),
            (
                "agent",
                "हो गया! आपका ऑर्डर प्रीपेड में बदल दिया गया है। पेमेंट लिंक: https://demo-pay.dellivery.example/DLVDEMO100003",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "COD_NOT_READY"}),
            ("OUTREACH_SENT", "agent", {"language": "hi"}),
            ("WRITE_PREPARED", "agent", {"action": "prepaid"}),
            ("WRITE_SUCCEEDED", "system", {"action": "prepaid"}),
        ],
        tms_write={
            "action": "prepaid",
            "endpoint": "/v1/shipments/DLVDEMO100003/payment-mode",
            "payload": {"mode": "prepaid"},
            "outcome_status": "written",
            "write_status": "succeeded",
            "attempts": 1,
            "http_code": 200,
            "response_json": {"payment_mode": "PREPAID_PENDING", "demo": True},
        },
    )

    # 4. Tamil open conversation
    add_case(
        awb="DLVDEMO100004",
        ndr_id="NDRDEMO004",
        brand_name="Plum",
        reason_code="FUTURE_DELIVERY_REQUESTED",
        remark="[DEMO] Customer asked to come later",
        cod=599,
        city="Chennai",
        pincode="600020",
        lang="ta",
        state=ConversationState.OPEN,
        minutes_ago=18,
        messages=[
            (
                "agent",
                "[DEMO] வணக்கம்! உங்கள் Plum COD ஆர்டர் (₹599, AWB DLVDEMO100004) டெலிவரிக்கு உங்களை தொடர்பு கொள்ள முடியவில்லை. இன்று முதல் அடுத்த 3 நாட்களுக்குள் (ஞாயிறு தவிர) தேதி மற்றும் நேரத்தை தெரிவிக்கவும்.",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "FUTURE_DELIVERY_REQUESTED"}),
            ("OUTREACH_SENT", "agent", {"language": "ta"}),
        ],
    )

    # 5. Completed RTO (Hindi)
    add_case(
        awb="DLVDEMO100005",
        ndr_id="NDRDEMO005",
        brand_name="Snitch",
        reason_code="CUSTOMER_REFUSED",
        remark="[DEMO] Customer says not ordered",
        cod=1299,
        city="Lucknow",
        pincode="226010",
        lang="hi",
        state=ConversationState.RTO,
        minutes_ago=65,
        outcome_action="rto",
        shipment_status="RTO_CONFIRMED",
        resolved=True,
        messages=[
            (
                "agent",
                "[DEMO] नमस्ते! आपके Snitch COD ऑर्डर (₹1299, AWB DLVDEMO100005) को अस्वीकार दर्ज किया गया है। क्या आप दोबारा डिलीवरी चाहते हैं या इसे वापस (RTO) करना चाहते हैं?",
                msg_cost,
            ),
            ("customer", "मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", 0.0),
            (
                "agent",
                "एक बार जांच लें — क्या घर में किसी और ने यह ऑर्डर किया हो सकता है? अगर आप फिर भी इसे वापस (RTO) करना चाहते हैं, तो 'हाँ' लिखें।",
                msg_cost,
            ),
            ("customer", "हाँ, सही है", 0.0),
            ("agent", "हो गया! आपके ऑर्डर का रिटर्न (RTO) कन्फर्म कर दिया गया है।", msg_cost),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "CUSTOMER_REFUSED"}),
            ("WRITE_PREPARED", "agent", {"action": "rto"}),
            ("WRITE_SUCCEEDED", "system", {"action": "rto"}),
        ],
        tms_write={
            "action": "rto",
            "endpoint": "/v1/shipments/DLVDEMO100005/rto",
            "payload": {"reason": "Customer refused / cancelled order"},
            "outcome_status": "written",
            "write_status": "succeeded",
            "attempts": 1,
            "http_code": 200,
            "response_json": {"status": "RTO_CONFIRMED", "demo": True},
        },
    )

    # 6. Unresolved TMS write handed over to ops (shows Take Over / Release / Manual Reply)
    add_case(
        awb="DLVDEMO100006",
        ndr_id="NDRDEMO006",
        brand_name="boAt",
        reason_code="CUSTOMER_NOT_REACHABLE",
        remark="[DEMO] Phone switched off",
        cod=799,
        city="Bengaluru",
        pincode="560038",
        lang="en",
        state=ConversationState.HUMAN,
        minutes_ago=40,
        unresolved_reason="[DEMO] Simulated TMS timeout; manual verification required",
        messages=[
            (
                "agent",
                "[DEMO] Hi! We missed you for your boAt COD order (Rs 799, AWB DLVDEMO100006). Reply with a date and slot.",
                msg_cost,
            ),
            ("customer", f"Deliver on {next_date} evening", 0.0),
            (
                "agent",
                f"Please confirm: reschedule delivery for {next_date} (evening slot). Reply Yes to confirm.",
                msg_cost,
            ),
            ("customer", "Yes, correct", 0.0),
            (
                "agent",
                "We could not confirm this update with our courier system right now, so nothing is confirmed yet. Our ops team has been notified and will follow up.",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "CUSTOMER_NOT_REACHABLE"}),
            ("WRITE_PREPARED", "agent", {"action": "reattempt"}),
            ("WRITE_UNRESOLVED", "system", {"status_code": 500, "attempts": 4}),
        ],
        tms_write={
            "action": "reattempt",
            "endpoint": "/v1/shipments/DLVDEMO100006/reattempt",
            "payload": {"date": next_date, "slot": "evening", "note": "DEMO"},
            "outcome_status": "failed_unresolved",
            "write_status": "unresolved",
            "attempts": 4,
            "http_code": 500,
            "last_error": "TMS 500: Simulated upstream timeout (demo)",
        },
    )

    # 7. STOP opt-out (shows blocked composer and compliance timeline)
    add_case(
        awb="DLVDEMO100007",
        ndr_id="NDRDEMO007",
        brand_name="Plum",
        reason_code="CUSTOMER_NOT_REACHABLE",
        remark="[DEMO] Phone switched off",
        cod=449,
        city="Hyderabad",
        pincode="500032",
        lang="en",
        state=ConversationState.OPTED_OUT,
        minutes_ago=55,
        outcome_action="opt_out",
        opted_out=True,
        messages=[
            (
                "agent",
                "[DEMO] Hi! We missed you for your Plum COD order (Rs 449, AWB DLVDEMO100007). Reply STOP to opt out.",
                msg_cost,
            ),
            ("customer", "STOP", 0.0),
            (
                "agent",
                "You have been opted out. We will not send you any more messages about this delivery.",
                msg_cost,
            ),
        ],
        timeline=[
            ("NDR_INGESTED", "system", {"demo": True, "reason_code": "CUSTOMER_NOT_REACHABLE"}),
            ("WRITE_PREPARED", "agent", {"action": "opt_out"}),
            ("OPT_OUT_COMPLETED", "customer", {"demo": True}),
        ],
        tms_write={
            "action": "opt_out",
            "endpoint": "/v1/shipments/DLVDEMO100007/opt-out",
            "payload": {},
            "outcome_status": "written",
            "write_status": "succeeded",
            "attempts": 1,
            "http_code": 200,
            "response_json": {"opted_out": True, "demo": True},
        },
    )


def create_demo_workspace(session: Session, cipher: FieldCipher, settings: Settings) -> User:
    cleanup_expired_demo_tenants(session, settings.demo_ttl_hours)

    active_count = int(
        session.execute(
            select(func.count(Tenant.id)).where(Tenant.name.like(f"{DEMO_TENANT_PREFIX}%"))
        ).scalar_one()
    )
    if active_count >= settings.demo_max_active_tenants:
        raise RuntimeError("Demo capacity reached. Please try again shortly.")

    short_id = uuid.uuid4().hex[:10]
    tenant = Tenant(
        name=f"{DEMO_TENANT_PREFIX}{short_id}",
        tms_key_hash=hash_secret(f"demo-internal-{uuid.uuid4().hex}"),
        tms_key_encrypted=cipher.encrypt("demo-tms-disabled"),
    )
    session.add(tenant)
    session.flush()

    demo_user = User(
        tenant_id=tenant.id,
        email=f"demo-{short_id}@demo.invalid",
        password_hash=hash_password(secrets.token_urlsafe(32)),
        role="demo",
        active=True,
    )
    session.add(demo_user)
    session.flush()

    seed_demo_data(session, tenant, cipher, settings)
    session.commit()
    return demo_user


def reset_demo_tenant(
    session: Session, user: User, cipher: FieldCipher, settings: Settings
) -> None:
    if user.role != "demo" or user.tenant_id is None:
        raise PermissionError("Not a demo user")
    tenant = session.get(Tenant, user.tenant_id)
    if tenant is None or not is_demo_tenant(tenant):
        raise PermissionError("Not a demo tenant")
    _delete_tenant_data(session, tenant.id, include_tenant=False)
    seed_demo_data(session, tenant, cipher, settings)
    session.commit()
