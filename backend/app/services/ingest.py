from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Brand, Conversation, Message, OptOut, Shipment, Tenant, TimelineEvent
from app.domain.templates import normalize_lang, opening_message
from app.domain.types import ConversationState
from app.security import FieldCipher, hash_phone, hash_secret


def get_or_create_tenant(
    session: Session,
    api_key: str,
    cipher: FieldCipher,
    *,
    name: str = "sandbox-tenant",
) -> Tenant:
    key_hash = hash_secret(api_key)
    tenant = session.execute(
        select(Tenant).where(Tenant.tms_key_hash == key_hash)
    ).scalar_one_or_none()
    if tenant is not None:
        return tenant
    tenant = Tenant(
        name=name[:120],
        tms_key_hash=key_hash,
        tms_key_encrypted=cipher.encrypt(api_key),
    )
    session.add(tenant)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        tenant = session.execute(select(Tenant).where(Tenant.tms_key_hash == key_hash)).scalar_one()
    return tenant


def get_or_create_brand(session: Session, tenant_id: Any, brand_name: str) -> Brand:
    name = (brand_name or "Default Brand").strip()[:120]
    brand = session.execute(
        select(Brand).where(Brand.tenant_id == tenant_id, Brand.name == name)
    ).scalar_one_or_none()
    if brand is not None:
        return brand
    brand = Brand(
        tenant_id=tenant_id,
        name=name,
        tone="warm_concise",
        allowed_actions=["reattempt", "address_update", "prepaid", "rto"],
        languages=["en", "hinglish", "hi", "ta"],
    )
    session.add(brand)
    session.flush()
    return brand


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def ingest_ndr_event(
    session: Session,
    tenant: Tenant,
    event: dict[str, Any],
    cipher: FieldCipher,
    *,
    message_cost_inr: float = 0.80,
    shipment_opted_out: bool = False,
) -> tuple[Conversation, bool]:
    """Idempotently ingest an NDR event and open its conversation if new.

    Returns (conversation, created).
    """
    awb = str(event["awb"])
    ndr_id = str(event["ndr_id"])

    existing_conv = session.execute(
        select(Conversation).where(
            Conversation.tenant_id == tenant.id,
            Conversation.awb == awb,
            Conversation.ndr_id == ndr_id,
        )
    ).scalar_one_or_none()
    if existing_conv is not None:
        return existing_conv, False

    brand = get_or_create_brand(session, tenant.id, str(event.get("brand", "Default Brand")))
    customer = event.get("customer") or {}
    address = event.get("address") or {}
    phone = str(customer.get("phone") or "")
    phone_hash = hash_phone(phone) if phone else ""
    name = str(customer.get("name") or "")
    line1 = str(address.get("line1") or "")
    city = str(address.get("city") or "")
    pincode = str(address.get("pincode") or "")
    items = event.get("items") or []
    pref_lang = customer.get("preferred_language")
    lang = normalize_lang(pref_lang)
    if brand.languages and lang.value not in brand.languages:
        lang = normalize_lang(brand.languages[0])

    is_opted_out = shipment_opted_out
    if not is_opted_out and phone_hash:
        opt_out_row = session.execute(
            select(OptOut).where(OptOut.tenant_id == tenant.id, OptOut.phone_hash == phone_hash)
        ).scalar_one_or_none()
        is_opted_out = opt_out_row is not None

    shipment = Shipment(
        tenant_id=tenant.id,
        brand_id=brand.id,
        awb=awb,
        ndr_id=ndr_id,
        reason_code=str(event.get("reason_code") or "CUSTOMER_NOT_REACHABLE"),
        courier_remark=str(event.get("courier_remark") or "")[:255],
        attempt_no=int(event.get("attempt_no") or 1),
        attempted_at=_parse_iso(event.get("attempted_at")),
        payment_mode=str(event.get("payment_mode") or "COD"),
        cod_amount=int(event.get("cod_amount") or 0),
        status="NDR",
        customer_name_encrypted=cipher.encrypt(name) if name else "",
        customer_phone_encrypted=cipher.encrypt(phone) if phone else "",
        customer_phone_hash=phone_hash,
        preferred_language=pref_lang,
        address_line1_encrypted=cipher.encrypt(line1) if line1 else "",
        address_city=city,
        address_pincode=pincode,
        items_json=items,
        opted_out=is_opted_out,
    )
    session.add(shipment)
    session.flush()

    initial_state = (
        ConversationState.OPTED_OUT.value if is_opted_out else ConversationState.OPEN.value
    )
    conv = Conversation(
        tenant_id=tenant.id,
        shipment_id=shipment.id,
        awb=awb,
        ndr_id=ndr_id,
        chat_token=secrets.token_urlsafe(24),
        state=initial_state,
        language=lang.value,
    )
    session.add(conv)
    session.flush()

    session.add(
        TimelineEvent(
            tenant_id=tenant.id,
            shipment_id=shipment.id,
            conversation_id=conv.id,
            event_type="NDR_INGESTED",
            actor="system",
            detail_json={
                "ndr_id": ndr_id,
                "reason_code": shipment.reason_code,
                "opted_out": is_opted_out,
            },
        )
    )

    if not is_opted_out:
        item_name = str(items[0]["name"]) if items and items[0].get("name") else "item"
        opening = opening_message(
            reason_code=shipment.reason_code,
            courier_remark=shipment.courier_remark,
            language=lang,
            brand=brand.name,
            cod_amount=shipment.cod_amount,
            awb=awb,
            item_name=item_name,
        )
        session.add(
            Message(
                conversation_id=conv.id,
                role="agent",
                text=opening,
                language=lang.value,
                estimated_cost_inr=message_cost_inr,
            )
        )
        session.add(
            TimelineEvent(
                tenant_id=tenant.id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="OUTREACH_SENT",
                actor="agent",
                detail_json={"language": lang.value, "reason_code": shipment.reason_code},
            )
        )
    else:
        session.add(
            TimelineEvent(
                tenant_id=tenant.id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="OUTREACH_SKIPPED_OPT_OUT",
                actor="system",
                detail_json={"reason": "existing_opt_out"},
            )
        )

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.execute(
            select(Conversation).where(
                Conversation.tenant_id == tenant.id,
                Conversation.awb == awb,
                Conversation.ndr_id == ndr_id,
            )
        ).scalar_one()
        return existing, False

    return conv, True
