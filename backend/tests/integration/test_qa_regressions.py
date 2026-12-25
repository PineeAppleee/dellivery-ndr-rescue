from __future__ import annotations

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.base import Base, make_engine
from app.db.models import Brand, TmsWrite
from app.domain.types import ActionType, ConversationState
from app.integrations.llm import HeuristicProvider
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.integrations.tms_client import TmsClient
from app.main import create_app
from app.security import FieldCipher
from app.services.agent import handle_customer_message
from app.services.ingest import get_or_create_tenant, ingest_ndr_event
from app.services.tms_writes import execute_write, prepare_write


def _event(awb: str, phone: str = "9876500001") -> dict[str, object]:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "boAt",
        "reason_code": "ADDRESS_ISSUE",
        "courier_remark": "Landmark needed",
        "attempt_no": 1,
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Meera", "phone": phone, "preferred_language": "en"},
        "address": {"line1": "22 Park St", "city": "Mumbai", "pincode": "400021"},
        "items": [{"sku": "S1", "name": "Cable", "qty": 1}],
    }


async def test_stop_after_unresolved_reattempt_writes_real_opt_out(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    tenant = get_or_create_tenant(db_session, "qa-stop-after", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBQA1"), cipher)
    from app.db.models import Shipment

    shipment = db_session.get(Shipment, conv.shipment_id)
    assert shipment is not None
    w1 = prepare_write(
        db_session,
        conv,
        shipment,
        ActionType.REATTEMPT,
        {"date": "2026-12-26", "slot": "morning", "note": "test"},
    )
    opt_out_hits = 0

    def opt_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal opt_out_hits
        opt_out_hits += 1
        return httpx.Response(200, json={"opted_out": True})

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/AWBQA1/reattempt").mock(
            return_value=httpx.Response(500, json={"error": {"code": "INTERNAL"}})
        )
        mock.post("/v1/shipments/AWBQA1/opt-out").mock(side_effect=opt_handler)
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
        ok, _, err = await execute_write(db_session, w1.id, client, cipher, inline=True)
        assert not ok and err == "unresolved"
        db_session.refresh(conv)
        assert conv.state == ConversationState.HUMAN.value

        # Customer now sends STOP while conversation is in HUMAN state
        replies = await handle_customer_message(
            db_session,
            conv.id,
            "STOP",
            llm=HeuristicProvider(),
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        await client.aclose()

    assert len(replies) == 1
    assert opt_out_hits == 1
    db_session.refresh(conv)
    assert conv.state == ConversationState.OPTED_OUT.value
    writes = list(
        db_session.execute(select(TmsWrite).where(TmsWrite.conversation_id == conv.id)).scalars()
    )
    assert len(writes) == 2
    assert {w.endpoint for w in writes} == {
        "/v1/shipments/AWBQA1/reattempt",
        "/v1/shipments/AWBQA1/opt-out",
    }


async def test_unserviceable_6digit_pincode_rejected(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    tenant = get_or_create_tenant(db_session, "qa-unserv", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBQA2", phone="9876500002"), cipher)

    with respx.mock(base_url="https://tms.test") as mock:
        mock.get("/v1/pincodes/999999").mock(
            return_value=httpx.Response(
                200, json={"pincode": "999999", "valid": True, "serviceable": False}
            )
        )
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
        replies = await handle_customer_message(
            db_session,
            conv.id,
            "The address is wrong. It is Flat 1, Main St, near Park, pincode 999999",
            llm=HeuristicProvider(),
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        await client.aclose()

    assert "not serviceable" in replies[0].lower()
    db_session.refresh(conv)
    assert conv.state == ConversationState.OPEN.value


def test_rbac_brand_validation_takeover_and_metrics_contacted(
    test_settings: Settings,
) -> None:
    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(test_settings, start_workers=False)
    cipher = FieldCipher(test_settings.encryption_key)
    with app.state.session_factory() as s:
        tenant = get_or_create_tenant(s, "qa-rbac-key", cipher)
        c_open, _ = ingest_ndr_event(s, tenant, _event("AWBOPEN", phone="9000000010"), cipher)
        c_skip, _ = ingest_ndr_event(
            s, tenant, _event("AWBSKIP", phone="9000000011"), cipher, shipment_opted_out=True
        )
        brand = s.execute(select(Brand)).scalar_one()
        open_id, skip_id, brand_id = str(c_open.id), str(c_skip.id), str(brand.id)
        open_token = c_open.chat_token

    with TestClient(app) as client:
        # Agent can read brands but cannot edit them (403)
        r_agent = client.post(
            "/v1/auth/login",
            json={"email": "agent@test.example", "password": "agent-password"},
        )
        assert r_agent.status_code == 200
        assert client.get("/v1/brands").status_code == 200
        assert client.patch(f"/v1/brands/{brand_id}", json={"tone": "formal"}).status_code == 403

        # Metrics exclude skipped opt-out from contacted count
        m = client.get("/v1/metrics").json()
        assert m["contacted"] == 1
        assert m["opted_out"] == 1

        # Takeover/reply blocked on opted-out conversation
        assert client.post(f"/v1/conversations/{skip_id}/takeover").status_code == 409
        assert (
            client.post(f"/v1/conversations/{skip_id}/reply", json={"text": "hi"}).status_code
            == 409
        )

        # Bad UUID returns 400 cleanly
        assert client.post("/v1/conversations/not-a-uuid/takeover").status_code == 400
        assert client.post(f"/v1/conversations/{open_id}/takeover").status_code == 200
        assert client.post(f"/v1/conversations/{open_id}/release").status_code == 200

        # Admin validates brand fields
        client.post("/v1/auth/logout")
        client.post(
            "/v1/auth/login",
            json={"email": "admin@test.example", "password": "admin-password"},
        )
        assert client.patch(f"/v1/brands/{brand_id}", json={"tone": "invalid"}).status_code == 400
        assert (
            client.patch(f"/v1/brands/{brand_id}", json={"allowed_actions": ["hack"]}).status_code
            == 400
        )
        assert (
            client.patch(
                f"/v1/brands/{brand_id}",
                json={"tone": "formal", "allowed_actions": ["reattempt", "prepaid"]},
            ).status_code
            == 200
        )

        # Chat endpoint rate limits cleanly (429)
        for _ in range(test_settings.chat_rate_limit_per_min):
            client.post(f"/v1/chat/{open_token}", json={"text": "hello"})
        r_rl = client.post(f"/v1/chat/{open_token}", json={"text": "hello again"})
        assert r_rl.status_code == 429
