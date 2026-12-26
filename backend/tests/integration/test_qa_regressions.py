from __future__ import annotations

import httpx
import pytest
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
from app.services.tms_writes import endpoint_for_action, execute_write, prepare_write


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


def test_production_rejects_default_or_weak_secrets(test_settings: Settings) -> None:
    strong_base = dict(
        app_env="production",
        database_url=test_settings.database_url,
        encryption_key=test_settings.encryption_key,
        session_secret="prod-session-secret-0123456789abcdefghijklmnopqrstuvwxyz",
        webhook_secret="prod-webhook-secret-0123456789",
        seed_admin_email="admin@prod.example",
        seed_admin_password="StrongAdminPassword!123",
        seed_agent_email="agent@prod.example",
        seed_agent_password="StrongAgentPassword!456",
    )

    bad_overrides: list[dict[str, str]] = [
        {"encryption_key": ""},
        {"session_secret": "dev-session-secret-change-me-32chars"},
        {"session_secret": "short-secret"},
        {"webhook_secret": "dev-webhook-secret"},
        {"webhook_secret": "short"},
        {"seed_admin_password": "change-me-admin"},
        {"seed_agent_password": "change-me-agent"},
    ]
    for override in bad_overrides:
        cfg = Settings(**{**strong_base, **override})  # type: ignore[arg-type]
        with pytest.raises(RuntimeError):
            create_app(cfg, start_workers=False)

    valid_app = create_app(Settings(**strong_base), start_workers=False)  # type: ignore[arg-type]
    valid_app.state.engine.dispose()


async def test_awb_and_pincode_path_traversal_rejected(test_settings: Settings) -> None:
    calls: list[httpx.Request] = []
    with respx.mock(base_url="https://tms.test", assert_all_called=False) as mock:
        mock.route().mock(side_effect=lambda req: (calls.append(req), httpx.Response(200))[1])
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)

        with pytest.raises(ValueError, match="AWB"):
            await client.get_shipment("k", "../../v1/sandbox/tenants")
        with pytest.raises(ValueError, match="pincode"):
            await client.check_pincode("k", "../../v1/sandbox/tenants")
        with pytest.raises(ValueError, match="endpoint"):
            await client.execute_write(
                "k",
                method="POST",
                endpoint="/v1/sandbox/tenants",
                payload={},
                idempotency_key="k1",
            )
        with pytest.raises(ValueError, match="AWB"):
            endpoint_for_action("../evil", ActionType.REATTEMPT)
        await client.aclose()

    assert calls == []

    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()
    app = create_app(test_settings, start_workers=False)
    with TestClient(app) as tc:
        r_eval = tc.post(
            "/api/eval/conversations",
            json={"awb": "../../v1/sandbox/tenants", "tms_api_key": "k"},
        )
        assert r_eval.status_code == 422

        r_wh = tc.post(
            "/webhooks/tms?token=test-webhook-secret",
            json={"awb": "../../v1/sandbox/tenants", "ndr_id": "N1"},
        )
        assert r_wh.status_code == 400


async def test_opt_out_on_tms_500_stays_pending_and_honest(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    from app.services.tms_writes import recover_pending_writes

    tenant = get_or_create_tenant(db_session, "qa-opt-retry", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBOPT500", phone="9876500099"), cipher)
    attempts: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        attempts.append(req.headers["Idempotency-Key"])
        if len(attempts) == 1:
            return httpx.Response(500, json={"error": {"code": "INTERNAL"}})
        return httpx.Response(200, json={"opted_out": True})

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/AWBOPT500/opt-out").mock(side_effect=handler)
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
        replies = await handle_customer_message(
            db_session,
            conv.id,
            "STOP",
            llm=HeuristicProvider(),
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        assert "pending" in replies[0].lower()
        db_session.refresh(conv)
        assert conv.state == ConversationState.OPTED_OUT.value
        assert conv.unresolved_reason is not None
        write = db_session.execute(
            select(TmsWrite).where(TmsWrite.conversation_id == conv.id)
        ).scalar_one()
        assert write.status == "pending"

        # Simulate retry window elapsed -> background worker completes sync with SAME key
        from datetime import UTC, datetime, timedelta

        write.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
        db_session.commit()
        recovered = await recover_pending_writes(db_session, client, cipher)
        await client.aclose()

    assert recovered == 1
    assert len(attempts) == 2 and len(set(attempts)) == 1
    db_session.refresh(write)
    db_session.refresh(conv)
    assert write.status == "succeeded"
    assert conv.unresolved_reason is None


async def test_discount_clears_pending_confirmation_and_rescued_cannot_reopen(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    from datetime import date
    from unittest.mock import patch

    tenant = get_or_create_tenant(db_session, "qa-confirm-clear", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBCONF1", phone="9876500088"), cipher)
    writes: list[httpx.Request] = []

    with (
        patch("app.services.agent.today_ist", return_value=date(2026, 12, 25)),
        respx.mock(base_url="https://tms.test", assert_all_called=False) as mock,
    ):
        mock.post("/v1/shipments/AWBCONF1/reattempt").mock(
            side_effect=lambda req: (
                writes.append(req),
                httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED"}),
            )[1]
        )
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
        llm = HeuristicProvider()
        await handle_customer_message(
            db_session,
            conv.id,
            "Deliver tomorrow morning",
            llm=llm,
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        db_session.refresh(conv)
        assert conv.state == ConversationState.AWAITING_CONFIRMATION.value
        await handle_customer_message(
            db_session,
            conv.id,
            "Give me 20% discount",
            llm=llm,
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        db_session.refresh(conv)
        assert conv.state == ConversationState.OPEN.value
        assert conv.pending_action_json is None

        # Saying "Okay" now must NOT execute the old reattempt
        await handle_customer_message(
            db_session,
            conv.id,
            "Okay",
            llm=llm,
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        assert len(writes) == 0

        # A rescued conversation must never re-open on another message
        conv.state = ConversationState.RESCUED.value
        db_session.commit()
        r_after = await handle_customer_message(
            db_session,
            conv.id,
            "Deliver tomorrow evening",
            llm=llm,
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
        await client.aclose()

    db_session.refresh(conv)
    assert conv.state == ConversationState.RESCUED.value
    assert "already confirmed" in r_after[0].lower()


async def test_failed_permanent_not_rehit_and_new_payload_gets_new_key(
    db_session: Session, cipher: FieldCipher
) -> None:
    from app.db.models import Shipment

    tenant = get_or_create_tenant(db_session, "qa-write-opt-a", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBOPTA", phone="9876500077"), cipher)
    ship = db_session.get(Shipment, conv.shipment_id)
    assert ship is not None

    w1 = prepare_write(
        db_session,
        conv,
        ship,
        ActionType.REATTEMPT,
        {"date": "2026-12-27", "slot": "morning", "note": "old"},
    )
    hits_422 = 0
    seen_keys: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal hits_422
        seen_keys.append(req.headers["Idempotency-Key"])
        if len(seen_keys) == 1:
            hits_422 += 1
            return httpx.Response(422, json={"error": {"code": "SUNDAY", "message": "No Sunday"}})
        return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED"})

    with respx.mock(base_url="https://tms.test") as mock:
        mock.post("/v1/shipments/AWBOPTA/reattempt").mock(side_effect=handler)
        client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)

        # First call fails permanently; second call must short-circuit without hitting TMS
        ok1, _, err1 = await execute_write(db_session, w1.id, client, cipher, inline=True)
        ok2, _, err2 = await execute_write(db_session, w1.id, client, cipher, inline=True)
        assert not ok1 and err1 == "permanent"
        assert not ok2 and err2 == "permanent"
        assert hits_422 == 1 and len(seen_keys) == 1

        # Same payload returns existing failed_permanent write (no new key)
        w1_same = prepare_write(
            db_session,
            conv,
            ship,
            ActionType.REATTEMPT,
            {"date": "2026-12-27", "slot": "morning", "note": "old"},
        )
        assert w1_same.id == w1.id

        # New payload after failed_permanent gets a NEW TmsWrite and collision-free key
        w2 = prepare_write(
            db_session,
            conv,
            ship,
            ActionType.REATTEMPT,
            {"date": "2026-12-28", "slot": "evening", "note": "new"},
        )
        assert w2.id != w1.id
        assert w2.idempotency_key != w1.idempotency_key
        assert w2.idempotency_key.startswith(f"ndr-{w1.outcome_id}-r1-")

        ok3, _, err3 = await execute_write(db_session, w2.id, client, cipher, inline=True)
        await client.aclose()

    assert ok3 and err3 is None
    assert len(seen_keys) == 2 and len(set(seen_keys)) == 2


async def test_gemini_uses_header_not_query_param() -> None:
    from app.domain.types import Language
    from app.integrations.llm import GeminiProvider, LLMContext

    captured: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured.append(req)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": '{"language":"en","intent":"off_topic","reply":"hi"}'}
                            ]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        prov = GeminiProvider(api_key="super-secret-gemini-key", http_client=hc)
        ctx = LLMContext(
            reason_code="CUSTOMER_NOT_REACHABLE",
            state="open",
            language=Language.EN,
            city="Pune",
            allowed_actions=["reattempt"],
            history=[],
            masked_user_message="hi",
            valid_dates=["2026-12-26"],
            today_ist_iso="2026-12-25",
        )
        await prov.decide(ctx)

    assert len(captured) == 1
    assert "super-secret-gemini-key" not in str(captured[0].url)
    assert captured[0].headers["x-goog-api-key"] == "super-secret-gemini-key"


def test_chunked_body_limit_login_rate_limit_and_chat_invalid_token(
    test_settings: Settings,
) -> None:
    from app.api import chat as chat_api

    chat_api._chat_hits.clear()
    chat_api._ip_hits.clear()
    cfg = test_settings.model_copy(update={"max_request_body_bytes": 64})
    engine = make_engine(cfg.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(cfg, start_workers=False)
    with TestClient(app) as tc:
        # Chunked body exceeding max_request_body_bytes -> 413
        def gen() -> object:
            yield b'{"text":"' + (b"a" * 200) + b'"}'

        r_chunk = tc.post(
            "/v1/chat/nonexistent-token",
            content=gen(),  # type: ignore[arg-type]
            headers={"content-type": "application/json"},
        )
        assert r_chunk.status_code == 413

        # Invalid chat token returns 404 without polluting _chat_hits
        r_bad_tok = tc.post("/v1/chat/does-not-exist-xyz", json={"text": "hi"})
        assert r_bad_tok.status_code == 404
        assert "does-not-exist-xyz" not in chat_api._chat_hits

        # Login rate limit triggers 429 on repeated attempts
        statuses = [
            tc.post(
                "/v1/auth/login",
                json={"email": "brute@test.example", "password": "wrong"},
            ).status_code
            for _ in range(11)
        ]
        assert statuses[-1] == 429


def test_normalize_phone_leading_zero() -> None:
    from app.security import hash_phone

    assert hash_phone("+91 9876543210") == hash_phone("09876543210")
    assert hash_phone("9876543210") == hash_phone("09876543210")


async def test_reminder_handles_stalled_awaiting_confirmation(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    from datetime import UTC, date, datetime, timedelta
    from unittest.mock import patch

    from app.db.models import Message
    from app.workers.runner import process_reminders

    tenant = get_or_create_tenant(db_session, "qa-rem-await", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBREMAW", phone="9876500066"), cipher)
    client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
    with patch("app.services.agent.today_ist", return_value=date(2026, 12, 25)):
        await handle_customer_message(
            db_session,
            conv.id,
            "Deliver tomorrow morning",
            llm=HeuristicProvider(),
            tms_client=client,
            cipher=cipher,
            settings=test_settings,
        )
    await client.aclose()
    db_session.refresh(conv)
    assert conv.state == ConversationState.AWAITING_CONFIRMATION.value

    stale_ts = datetime.now(UTC) - timedelta(hours=2)
    msgs = db_session.execute(select(Message).where(Message.conversation_id == conv.id)).scalars()
    for m in msgs:
        m.created_at = stale_ts
    conv.updated_at = stale_ts
    db_session.commit()

    rem, ho = process_reminders(db_session, now=datetime.now(UTC))
    assert (rem, ho) == (1, 0)
    rem2, ho2 = process_reminders(db_session, now=datetime.now(UTC) + timedelta(minutes=35))
    assert (rem2, ho2) == (0, 1)
    db_session.refresh(conv)
    assert conv.state == ConversationState.HUMAN.value
    assert conv.pending_action_json is None


async def test_gemini_bad_json_and_empty_candidates_raise_runtime_error() -> None:
    from app.domain.types import Language
    from app.integrations.llm import GeminiProvider, LLMContext

    def empty_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    ctx = LLMContext(
        reason_code="CUSTOMER_NOT_REACHABLE",
        state="open",
        language=Language.EN,
        city="Pune",
        allowed_actions=["reattempt"],
        history=[],
        masked_user_message="hi",
        valid_dates=["2026-12-26"],
        today_ist_iso="2026-12-25",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(empty_handler)) as hc:
        prov = GeminiProvider(api_key="k", http_client=hc)
        with pytest.raises(RuntimeError, match="invalid structured output"):
            await prov.decide(ctx)


async def test_address_missing_pincode_and_brand_context_and_reattempt_clear(
    db_session: Session, cipher: FieldCipher, test_settings: Settings
) -> None:
    from app.domain.types import Intent, Language
    from app.integrations.llm import LLMContext, LLMDecision

    seen_ctx: list[LLMContext] = []

    class CaptureLLM:
        async def decide(self, ctx: LLMContext) -> LLMDecision:
            seen_ctx.append(ctx)
            if "address" in ctx.masked_user_message.lower():
                return LLMDecision(language=Language.EN, intent=Intent.ADDRESS_UPDATE)
            return LLMDecision(
                language=Language.EN,
                intent=Intent.REATTEMPT,
                date="2026-12-27",
                slot="morning",
            )

    tenant = get_or_create_tenant(db_session, "qa-s3-agent", cipher)
    conv, _ = ingest_ndr_event(db_session, tenant, _event("AWBS3AG", phone="9876500055"), cipher)
    brand = db_session.execute(select(Brand).where(Brand.tenant_id == tenant.id)).scalar_one()
    brand.tone = "formal"
    brand.languages = ["en", "hi"]
    db_session.commit()

    client = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=1)
    r_addr = await handle_customer_message(
        db_session,
        conv.id,
        "I want to update my address",
        llm=CaptureLLM(),
        tms_client=client,
        cipher=cipher,
        settings=test_settings,
    )
    assert "6-digit pincode" in r_addr[0].lower()
    assert "''" not in r_addr[0]
    assert seen_ctx[0].tone == "formal"
    assert seen_ctx[0].allowed_languages == ["en", "hi"]

    conv.state = ConversationState.AWAITING_CONFIRMATION.value
    conv.pending_action_json = {"action": "prepaid", "payload": {"mode": "prepaid"}}
    db_session.commit()
    await handle_customer_message(
        db_session,
        conv.id,
        "bad date please",
        llm=CaptureLLM(),
        tms_client=client,
        cipher=cipher,
        settings=test_settings,
    )
    await client.aclose()
    db_session.refresh(conv)
    assert conv.state == ConversationState.OPEN.value
    assert conv.pending_action_json is None


def test_console_s3_guards_whitespace_and_security_headers(test_settings: Settings) -> None:
    from app.db.models import Conversation

    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(test_settings, start_workers=False)
    cipher = FieldCipher(test_settings.encryption_key)
    with app.state.session_factory() as s:
        tenant = get_or_create_tenant(s, "qa-s3-console", cipher)
        c_abuse, _ = ingest_ndr_event(s, tenant, _event("AWBAB1", phone="9000000081"), cipher)
        c_abuse.state = ConversationState.CLOSED_ABUSE.value
        c_write, _ = ingest_ndr_event(s, tenant, _event("AWBWR1", phone="9000000082"), cipher)
        c_write.state = ConversationState.WRITING.value
        c_open, _ = ingest_ndr_event(s, tenant, _event("AWBOP1", phone="9000000083"), cipher)
        brand = s.execute(select(Brand)).scalar_one()
        abuse_id, write_id, open_id, open_tok, brand_id = (
            str(c_abuse.id),
            str(c_write.id),
            str(c_open.id),
            c_open.chat_token,
            str(brand.id),
        )
        s.commit()

    with TestClient(app) as tc:
        rh = tc.get("/health")
        assert rh.headers["x-content-type-options"] == "nosniff"
        assert rh.headers["x-frame-options"] == "DENY"
        assert rh.headers["referrer-policy"] == "no-referrer"

        assert tc.post(f"/v1/chat/{open_tok}", json={"text": "   "}).status_code == 422

        tc.post(
            "/v1/auth/login",
            json={"email": "admin@test.example", "password": "admin-password"},
        )
        assert tc.post(f"/v1/conversations/{write_id}/takeover").status_code == 409
        assert (
            tc.post(f"/v1/conversations/{abuse_id}/reply", json={"text": "hi"}).status_code == 409
        )
        assert tc.patch(f"/v1/brands/{brand_id}", json={"allowed_actions": []}).status_code == 400
        assert tc.patch(f"/v1/brands/{brand_id}", json={"languages": []}).status_code == 400

        # Manual ops reply automatically enables human takeover
        r_rep = tc.post(f"/v1/conversations/{open_id}/reply", json={"text": "Hi, ops here"})
        assert r_rep.status_code == 200
        with app.state.session_factory() as s:
            import uuid

            refreshed = s.get(Conversation, uuid.UUID(open_id))
            assert refreshed is not None and refreshed.human_takeover is True
