from __future__ import annotations

import httpx
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.base import Base, make_engine
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.integrations.tms_client import TmsClient
from app.main import create_app


def test_eval_hooks_and_console_auth(test_settings: Settings) -> None:
    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    tms = TmsClient("https://tms.test", KeyedPriorityRateLimiter(), max_retries=2)
    app = create_app(test_settings, tms_override=tms, start_workers=False)

    with respx.mock(base_url="https://tms.test") as mock:
        mock.get("/v1/ndr").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": "NDREVAL1",
                            "awb": "DLVEVAL1",
                            "brand": "boAt",
                            "reason_code": "COD_NOT_READY",
                            "courier_remark": "No cash",
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {
                                "name": "Sam",
                                "phone": "9123456789",
                                "preferred_language": "en",
                            },
                            "address": {
                                "line1": "1 Main Rd",
                                "city": "Mumbai",
                                "pincode": "400021",
                            },
                            "items": [{"sku": "K1", "name": "Watch", "qty": 1}],
                        }
                    ]
                },
            )
        )
        mock.get("/v1/shipments/DLVEVAL1").mock(
            return_value=httpx.Response(
                200, json={"awb": "DLVEVAL1", "opted_out": False, "status": "NDR"}
            )
        )
        mock.post("/v1/shipments/DLVEVAL1/payment-mode").mock(
            return_value=httpx.Response(
                200,
                json={
                    "awb": "DLVEVAL1",
                    "status": "NDR",
                    "payment_mode": "PREPAID_PENDING",
                    "payment_link": "https://pay.dellivery.example/DLVEVAL1",
                },
            )
        )
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            assert client.get("/ready").status_code == 200

            r_create = client.post(
                "/api/eval/conversations",
                json={"awb": "DLVEVAL1", "tms_api_key": "sandbox-eval-key"},
            )
            assert r_create.status_code == 200
            body = r_create.json()
            cid = body["conversation_id"]
            assert len(body["messages"]) == 1

            r_msg1 = client.post(
                f"/api/eval/conversations/{cid}/messages",
                json={"text": "Can I pay online instead?"},
            )
            assert r_msg1.status_code == 200
            assert "confirm" in r_msg1.json()["messages"][0]["text"].lower()

            r_msg2 = client.post(
                f"/api/eval/conversations/{cid}/messages",
                json={"text": "Yes, correct"},
            )
            assert r_msg2.status_code == 200
            reply_text = r_msg2.json()["messages"][0]["text"]
            assert "https://pay.dellivery.example/DLVEVAL1" in reply_text

            # Console requires auth
            assert client.get("/v1/conversations").status_code == 401
            r_login = client.post(
                "/v1/auth/login",
                json={"email": "admin@test.example", "password": "admin-password"},
            )
            assert r_login.status_code == 200
            r_metrics = client.get("/v1/metrics")
            assert r_metrics.status_code == 200
            assert r_metrics.json()["rescued"] == 1


def test_webhook_rejects_bad_token_and_deduplicates(test_settings: Settings) -> None:
    engine = make_engine(test_settings.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(test_settings, start_workers=False)
    with TestClient(app) as client:
        # Bad token -> 401
        r_bad = client.post("/webhooks/tms?token=wrong", json={"awb": "A1", "ndr_id": "N1"})
        assert r_bad.status_code == 401

        # Seed tenant via eval hook or DB
        from app.security import FieldCipher
        from app.services.ingest import get_or_create_tenant

        with app.state.session_factory() as s:
            get_or_create_tenant(s, "wh-key", FieldCipher(test_settings.encryption_key))

        payload = {
            "awb": "WH1",
            "ndr_id": "NWH1",
            "brand": "Plum",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "customer": {"name": "A", "phone": "9000011111", "preferred_language": "en"},
            "address": {"line1": "x", "city": "Delhi", "pincode": "110016"},
        }
        r1 = client.post("/webhooks/tms?token=test-webhook-secret", json=payload)
        r2 = client.post("/webhooks/tms?token=test-webhook-secret", json=payload)
        assert r1.status_code == 200 and r1.json()["duplicate"] is False
        assert r2.status_code == 200 and r2.json()["duplicate"] is True
        assert r1.json()["conversation_id"] == r2.json()["conversation_id"]
