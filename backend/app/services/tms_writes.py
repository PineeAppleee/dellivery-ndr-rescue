from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Conversation, Outcome, Shipment, Tenant, TimelineEvent, TmsWrite
from app.domain.masking import redact_pii
from app.domain.rules import is_valid_awb
from app.domain.types import ActionType, ConversationState
from app.integrations.tms_client import (
    TmsAmbiguousWriteError,
    TmsClient,
    TmsPermanentError,
)
from app.security import FieldCipher

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def endpoint_for_action(awb: str, action: ActionType) -> str:
    clean_awb = (awb or "").strip()
    if not is_valid_awb(clean_awb):
        raise ValueError("Invalid AWB format")
    safe_awb = quote(clean_awb, safe="")
    return {
        ActionType.REATTEMPT: f"/v1/shipments/{safe_awb}/reattempt",
        ActionType.ADDRESS_UPDATE: f"/v1/shipments/{safe_awb}/address",
        ActionType.PREPAID: f"/v1/shipments/{safe_awb}/payment-mode",
        ActionType.RTO: f"/v1/shipments/{safe_awb}/rto",
        ActionType.OPT_OUT: f"/v1/shipments/{safe_awb}/opt-out",
    }[action]


def prepare_write(
    session: Session,
    conv: Conversation,
    shipment: Shipment,
    action: ActionType,
    payload: dict[str, Any],
) -> TmsWrite:
    """Persist Outcome and TmsWrite BEFORE calling the external TMS.

    Derives Idempotency-Key deterministically from the Outcome ID so retries
    after crashes or lost responses never trigger duplicate TMS mutations.
    """
    outcome = session.execute(
        select(Outcome).where(
            Outcome.conversation_id == conv.id,
            Outcome.action_type == action.value,
        )
    ).scalar_one_or_none()
    idempotency_key: str
    if outcome is None:
        outcome = Outcome(
            conversation_id=conv.id,
            tenant_id=conv.tenant_id,
            shipment_id=shipment.id,
            action_type=action.value,
            payload_json=payload,
            status="confirmed",
            confirmed_at=_utcnow(),
        )
        session.add(outcome)
        session.flush()
        idempotency_key = f"ndr-{outcome.id}"
    else:
        existing_writes = list(
            session.execute(
                select(TmsWrite)
                .where(TmsWrite.outcome_id == outcome.id)
                .order_by(TmsWrite.created_at.desc(), TmsWrite.id.desc())
            ).scalars()
        )
        latest = existing_writes[0] if existing_writes else None
        if latest is not None:
            if latest.status == "failed_permanent" and latest.payload_json != payload:
                canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
                digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]
                idempotency_key = f"ndr-{outcome.id}-r{len(existing_writes)}-{digest}"
                outcome.payload_json = payload
                outcome.status = "confirmed"
                outcome.confirmed_at = _utcnow()
            else:
                return latest
        else:
            idempotency_key = f"ndr-{outcome.id}"
    write = TmsWrite(
        outcome_id=outcome.id,
        tenant_id=conv.tenant_id,
        conversation_id=conv.id,
        awb=shipment.awb,
        endpoint=endpoint_for_action(shipment.awb, action),
        method="POST",
        payload_json=payload,
        idempotency_key=idempotency_key,
        status="pending",
        attempts=0,
        max_attempts=5,
        next_retry_at=_utcnow(),
    )
    session.add(write)
    conv.state = ConversationState.WRITING.value
    conv.pending_action_json = None
    session.add(
        TimelineEvent(
            tenant_id=conv.tenant_id,
            shipment_id=shipment.id,
            conversation_id=conv.id,
            event_type="WRITE_PREPARED",
            actor="agent",
            detail_json={"action": action.value, "idempotency_key": idempotency_key},
        )
    )
    session.commit()
    return write


async def execute_write(
    session: Session,
    write_id: uuid.UUID,
    tms_client: TmsClient,
    cipher: FieldCipher,
    *,
    inline: bool = False,
    allow_stale_in_flight: bool = False,
    retry_on_failure: bool = False,
) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Execute a prepared TmsWrite against the TMS using its persisted idempotency key.

    Returns (succeeded, response_json, error_kind) where error_kind is
    None | 'permanent' | 'unresolved' | 'retry_scheduled'.
    """
    stmt = select(TmsWrite).where(TmsWrite.id == write_id).with_for_update()
    write = session.execute(stmt).scalar_one_or_none()
    if write is None:
        return False, None, "permanent"
    if write.status == "succeeded":
        return True, write.response_json, None
    if write.status == "failed_permanent":
        return False, None, "permanent"
    if write.status == "unresolved":
        return False, None, "unresolved"
    if write.status == "in_flight" and not allow_stale_in_flight:
        return False, None, "retry_scheduled"

    tenant = session.get(Tenant, write.tenant_id)
    conv = session.get(Conversation, write.conversation_id)
    outcome = session.get(Outcome, write.outcome_id)
    if tenant is None or conv is None or outcome is None:
        return False, None, "permanent"
    shipment = session.get(Shipment, outcome.shipment_id)
    if shipment is None:
        return False, None, "permanent"

    api_key = cipher.decrypt(tenant.tms_key_encrypted)
    write.status = "in_flight"
    write.attempts += 1
    write.updated_at = _utcnow()
    session.commit()

    try:
        resp = await tms_client.execute_write(
            api_key,
            method=write.method,
            endpoint=write.endpoint,
            payload=write.payload_json,
            idempotency_key=write.idempotency_key,
        )
    except TmsPermanentError as exc:
        write.status = "failed_permanent"
        write.last_status_code = exc.status_code
        write.last_error = redact_pii(str(exc))[:500]
        outcome.status = "failed_unresolved"
        if outcome.action_type == ActionType.OPT_OUT.value:
            conv.state = ConversationState.OPTED_OUT.value
            conv.unresolved_reason = f"TMS opt-out rejected: {exc.code or exc.status_code}"
        else:
            conv.state = ConversationState.HUMAN.value
            conv.unresolved_reason = f"TMS rejected write: {exc.code or exc.status_code}"
        session.add(
            TimelineEvent(
                tenant_id=write.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="WRITE_FAILED_PERMANENT",
                actor="system",
                detail_json={"status_code": exc.status_code, "code": exc.code},
            )
        )
        session.commit()
        return False, None, "permanent"
    except TmsAmbiguousWriteError as exc:
        write.last_status_code = exc.status_code
        write.last_error = redact_pii(str(exc))[:500]
        exhausted = (inline and not retry_on_failure) or write.attempts >= write.max_attempts
        if exhausted:
            write.status = "unresolved"
            outcome.status = "failed_unresolved"
            if outcome.action_type == ActionType.OPT_OUT.value:
                conv.state = ConversationState.OPTED_OUT.value
                conv.unresolved_reason = "TMS opt-out unresolved; manual sync required"
            else:
                conv.state = ConversationState.HUMAN.value
                conv.unresolved_reason = "TMS write unresolved; manual verification required"
            session.add(
                TimelineEvent(
                    tenant_id=write.tenant_id,
                    shipment_id=shipment.id,
                    conversation_id=conv.id,
                    event_type="WRITE_UNRESOLVED",
                    actor="system",
                    detail_json={
                        "idempotency_key": write.idempotency_key,
                        "status_code": exc.status_code,
                        "attempts": write.attempts,
                    },
                )
            )
            session.commit()
            logger.warning(
                "tms_write_unresolved awb=%s key=%s attempts=%s",
                write.awb,
                write.idempotency_key,
                write.attempts,
            )
            return False, None, "unresolved"
        backoff = min(300, 10 * (2 ** (write.attempts - 1)))
        write.status = "pending"
        write.next_retry_at = _utcnow() + timedelta(seconds=backoff)
        if outcome.action_type == ActionType.OPT_OUT.value:
            conv.state = ConversationState.OPTED_OUT.value
            conv.unresolved_reason = "TMS opt-out sync pending; retry scheduled"
        session.commit()
        return False, None, "retry_scheduled"

    write.status = "succeeded"
    write.last_status_code = 200
    write.last_error = None
    write.response_json = resp
    outcome.status = "written"

    action = ActionType(outcome.action_type)
    if "status" in resp and resp["status"]:
        shipment.status = str(resp["status"])
    if resp.get("payment_mode"):
        shipment.payment_mode = str(resp["payment_mode"])
    if resp.get("payment_link"):
        shipment.payment_link = str(resp["payment_link"])
    if resp.get("opted_out") is True or action == ActionType.OPT_OUT:
        shipment.opted_out = True
    if action == ActionType.ADDRESS_UPDATE:
        shipment.address_pincode = str(write.payload_json.get("pincode", shipment.address_pincode))
        shipment.address_city = str(write.payload_json.get("city", shipment.address_city))
        if write.payload_json.get("line1"):
            shipment.address_line1_encrypted = cipher.encrypt(str(write.payload_json["line1"]))

    if action == ActionType.RTO:
        conv.state = ConversationState.RTO.value
    elif action == ActionType.OPT_OUT:
        conv.state = ConversationState.OPTED_OUT.value
    else:
        conv.state = ConversationState.RESCUED.value
    conv.outcome_action = action.value
    conv.resolved_at = _utcnow()
    conv.unresolved_reason = None

    session.add(
        TimelineEvent(
            tenant_id=write.tenant_id,
            shipment_id=shipment.id,
            conversation_id=conv.id,
            event_type="WRITE_SUCCEEDED",
            actor="system",
            detail_json={"action": action.value, "idempotency_key": write.idempotency_key},
        )
    )
    session.commit()
    return True, resp, None


async def recover_pending_writes(
    session: Session,
    tms_client: TmsClient,
    cipher: FieldCipher,
    *,
    stale_after_seconds: int = 120,
    limit: int = 10,
) -> int:
    now = _utcnow()
    stale_cutoff = now - timedelta(seconds=stale_after_seconds)
    rows = list(
        session.execute(
            select(TmsWrite.id, TmsWrite.status)
            .join(Tenant, TmsWrite.tenant_id == Tenant.id)
            .where(
                Tenant.name.not_like("demo-%"),
                ((TmsWrite.status == "pending") & (TmsWrite.next_retry_at <= now))
                | ((TmsWrite.status == "in_flight") & (TmsWrite.updated_at <= stale_cutoff)),
            )
            .order_by(TmsWrite.created_at)
            .limit(limit)
        ).all()
    )
    processed = 0
    for wid, status in rows:
        await execute_write(
            session,
            wid,
            tms_client,
            cipher,
            inline=False,
            allow_stale_in_flight=(status == "in_flight"),
            retry_on_failure=True,
        )
        processed += 1
    return processed
