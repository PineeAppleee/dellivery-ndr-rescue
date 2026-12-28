from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Shipment, TmsWrite
from app.domain.types import ActionType, ConversationState
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.integrations.tms_client import TmsClient
from app.security import FieldCipher
from app.services.ingest import get_or_create_tenant, ingest_ndr_event
from app.services.tms_writes import execute_write, prepare_write, recover_pending_writes


def _sample_event(awb: str = "DLVTEST1", ndr_id: str = "NDRTEST1") -> dict[str, object]:
    return {
        "ndr_id": ndr_id,
        "awb": awb,
        "brand": "boAt",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Phone switched off",
        "attempt_no": 1,
        "payment_mode": "COD",
        "cod_amount": 699,
        "customer": {"name": "Asha Rao", "phone": "9876543210", "preferred_language": "en"},
        "address": {"line1": "12 MG Road", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "SKU1", "name": "Earbuds", "qty": 1}],
    }


async def test_lost_write_response_retries_with_same_idempotency_key(
    db_session: Session, cipher: FieldCipher
) -> None:
    tenant = get_or_create_tenant(db_session, "tms-key-1", cipher)
    conv, created = ingest_ndr_event(db_session, tenant, _sample_event(), cipher)
    assert created
    from app.db.models import Shipment

    shipment = db_session.get(Shipment, conv.shipment_id)
    assert shipment is not None
    write = prepare_write(
        db_session,
        conv,
        shipment,
        ActionType.REATTEMPT,
        {"date": "2026-12-26", "slot": "morning", "note": "test"},
    )
    seen_keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_keys.append(request.headers["Idempotency-Key"])
        if len(seen_keys) == 1:
            # Simulates TMS succeeding server-side while response is lost in transit
            raise httpx.ReadTimeout("connection dropped", request=request)
        if len(seen_keys) == 2:
            return httpx.Response(
                429, headers={"Retry-After": "0.5"}, json={"error": {"code": "RATE_LIMIT"}}
            )
        if len(seen_keys) == 3:
            return httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "boom"}})
        return httpx.Response(200, json={"awb": "DLVTEST1", "status": "REATTEMPT_SCHEDULED"})

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/DLVTEST1/reattempt").mock(side_effect=handler)
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=4)
        ok, resp, err = await execute_write(db_session, write.id, client, cipher, inline=True)
        await client.aclose()

    assert ok and err is None and resp is not None
    assert len(seen_keys) == 4
    assert len(set(seen_keys)) == 1
    assert seen_keys[0] == write.idempotency_key
    db_session.refresh(conv)
    assert conv.state == ConversationState.RESCUED.value


async def test_unresolved_write_and_crash_recovery(
    db_session: Session, cipher: FieldCipher
) -> None:
    tenant = get_or_create_tenant(db_session, "tms-key-2", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _sample_event("DLVTEST2", "NDRTEST2"), cipher)
    from app.db.models import Shipment

    shipment = db_session.get(Shipment, conv.shipment_id)
    assert shipment is not None
    write = prepare_write(
        db_session,
        conv,
        shipment,
        ActionType.REATTEMPT,
        {"date": "2026-12-26", "slot": "evening", "note": "test"},
    )
    # Simulate worker crash mid-flight
    write.status = "in_flight"
    write.updated_at = datetime.now(UTC) - timedelta(minutes=5)
    db_session.commit()

    seen_keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_keys.append(request.headers["Idempotency-Key"])
        return httpx.Response(200, json={"awb": "DLVTEST2", "status": "REATTEMPT_SCHEDULED"})

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/DLVTEST2/reattempt").mock(side_effect=handler)
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=2)
        recovered = await recover_pending_writes(db_session, client, cipher)
        await client.aclose()

    assert recovered == 1
    assert seen_keys == [write.idempotency_key]
    db_session.refresh(conv)
    assert conv.state == ConversationState.RESCUED.value


async def test_exhausted_write_marks_unresolved_and_hands_to_human(
    db_session: Session, cipher: FieldCipher
) -> None:
    tenant = get_or_create_tenant(db_session, "tms-key-3", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _sample_event("DLVTEST3", "NDRTEST3"), cipher)
    from app.db.models import Shipment

    shipment = db_session.get(Shipment, conv.shipment_id)
    assert shipment is not None
    write = prepare_write(
        db_session,
        conv,
        shipment,
        ActionType.RTO,
        {"reason": "Customer cancelled"},
    )

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/DLVTEST3/rto").mock(
            return_value=httpx.Response(500, json={"error": {"code": "INTERNAL"}})
        )
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=2)
        ok, _, err = await execute_write(db_session, write.id, client, cipher, inline=True)
        await client.aclose()

    assert not ok and err == "unresolved"
    db_session.refresh(conv)
    assert conv.state == ConversationState.HUMAN.value
    refreshed_write = db_session.execute(
        select(TmsWrite).where(TmsWrite.id == write.id)
    ).scalar_one()
    assert refreshed_write.status == "unresolved"


def test_duplicate_ndr_ingest_creates_single_conversation(
    db_session: Session, cipher: FieldCipher
) -> None:
    tenant = get_or_create_tenant(db_session, "tms-key-dup", cipher)
    ev = _sample_event("DLVDUP1", "NDRDUP1")
    conv1, created1 = ingest_ndr_event(db_session, tenant, ev, cipher)
    conv2, created2 = ingest_ndr_event(db_session, tenant, ev, cipher)
    assert created1 and not created2
    assert conv1.id == conv2.id


def test_has_active_worker_tasks_allows_idle_neon_sleep(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    from app.services.demo import create_demo_workspace
    from app.workers.runner import has_active_worker_tasks

    assert has_active_worker_tasks(db_session) is False

    # Demo workspace open conversations must not keep Neon awake indefinitely
    create_demo_workspace(db_session, cipher, test_settings)
    assert has_active_worker_tasks(db_session) is False

    # Real open conversation keeps fast polling enabled until resolved
    tenant = get_or_create_tenant(db_session, "real-idle-check", cipher, name="real-pilot")
    conv, _ = ingest_ndr_event(db_session, tenant, _sample_event("DLVREAL1", "NDRREAL1"), cipher)
    assert has_active_worker_tasks(db_session) is True

    conv.state = ConversationState.RESCUED.value
    db_session.commit()
    assert has_active_worker_tasks(db_session) is False

    # Pending TMS write immediately triggers fast recovery polling
    shipment = db_session.get(Shipment, conv.shipment_id)
    assert shipment is not None
    prepare_write(
        db_session,
        conv,
        shipment,
        ActionType.REATTEMPT,
        {"date": "2026-12-26", "slot": "morning", "note": "test"},
    )
    assert has_active_worker_tasks(db_session) is True
