from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import console as console_api
from app.config import Settings
from app.db.base import Base, make_engine
from app.db.models import Brand, Tenant
from app.main import create_app
from app.security import FieldCipher
from app.services.demo import cleanup_expired_demo_tenants
from app.services.ingest import get_or_create_tenant, ingest_ndr_event


def _demo_settings(base: Settings, *, enabled: bool = True, limit: int = 5) -> Settings:
    return base.model_copy(
        update={
            "enable_demo_mode": enabled,
            "demo_create_rate_limit_per_min": limit,
            "demo_chat_rate_limit_per_min": 5,
            "demo_ttl_hours": 2,
        }
    )


def _real_event(awb: str = "REALAWB999") -> dict[str, object]:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "RealBrand",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Real event",
        "attempt_no": 1,
        "payment_mode": "COD",
        "cod_amount": 999,
        "customer": {"name": "Real Person", "phone": "9999911111", "preferred_language": "en"},
        "address": {"line1": "1 Real St", "city": "Delhi", "pincode": "110016"},
        "items": [{"sku": "R1", "name": "Real Item", "qty": 1}],
    }


def test_demo_disabled_returns_404_and_flag_false(test_settings: Settings) -> None:
    cfg = _demo_settings(test_settings, enabled=False)
    engine = make_engine(cfg.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(cfg, start_workers=False)
    with TestClient(app) as client:
        assert client.get("/v1/auth/config").json() == {"demo_enabled": False}
        assert client.post("/v1/auth/demo").status_code == 404


def test_demo_isolation_permissions_chat_reset_and_cleanup(test_settings: Settings) -> None:
    console_api._demo_hits.clear()
    cfg = _demo_settings(test_settings, enabled=True, limit=10)
    engine = make_engine(cfg.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    class ExplodingLLM:
        async def decide(self, _ctx: object) -> None:
            raise AssertionError("Demo mode must never call the configured LLM provider")

    app = create_app(cfg, llm_override=ExplodingLLM(), start_workers=False)  # type: ignore[arg-type]
    cipher = FieldCipher(cfg.encryption_key)
    with app.state.session_factory() as s:
        real_tenant = get_or_create_tenant(s, "real-prod-key", cipher, name="real-corp")
        real_conv, _ = ingest_ndr_event(s, real_tenant, _real_event(), cipher)
        real_conv_id = str(real_conv.id)
        real_tenant_id = real_tenant.id

    with TestClient(app) as client_a, TestClient(app) as client_b:
        assert client_a.get("/v1/auth/config").json() == {"demo_enabled": True}

        ra = client_a.post("/v1/auth/demo")
        assert ra.status_code == 200
        assert ra.json()["role"] == "demo"
        assert ra.json()["is_demo"] is True

        rb = client_b.post("/v1/auth/demo")
        assert rb.status_code == 200

        # Neither demo user can see real data or each other's data
        list_a = client_a.get("/v1/conversations").json()["items"]
        list_b = client_b.get("/v1/conversations").json()["items"]
        assert len(list_a) == 7
        assert len(list_b) == 7
        assert all(item["awb"].startswith("DLVDEMO") for item in list_a)
        assert {i["id"] for i in list_a}.isdisjoint({i["id"] for i in list_b})
        assert client_a.get(f"/v1/conversations/{real_conv_id}").status_code == 404
        conv_b_id = list_b[0]["id"]
        assert client_a.get(f"/v1/conversations/{conv_b_id}").status_code == 404
        assert client_a.post(f"/v1/conversations/{conv_b_id}/takeover").status_code == 404

        # Demo user cannot modify brand guardrails (admin-only -> 403)
        brand_a = client_a.get("/v1/brands").json()[0]
        assert (
            client_a.patch(f"/v1/brands/{brand_a['id']}", json={"tone": "formal"}).status_code
            == 403
        )

        # Demo user cannot log in via password endpoint
        assert (
            client_a.post(
                "/v1/auth/login",
                json={"email": ra.json()["email"], "password": "anything"},
            ).status_code
            == 401
        )

        # Confirming preloaded Hinglish re-attempt works purely via simulator (0 LLM/TMS calls)
        hinglish_item = next(i for i in list_a if i["awb"] == "DLVDEMO100001")
        token = hinglish_item["chat_token"]
        pub = client_a.get(f"/v1/chat/{token}")
        assert pub.status_code == 200 and pub.json()["is_demo"] is True

        r_confirm = client_a.post(f"/v1/chat/{token}", json={"text": "Haan sahi hai"})
        assert r_confirm.status_code == 200
        assert r_confirm.json()["state"] == "rescued"
        assert "ho gaya" in r_confirm.json()["replies"][0].lower()

        # Judge B's DLVDEMO100001 is completely untouched!
        b_item = next(i for i in list_b if i["awb"] == "DLVDEMO100001")
        assert b_item["state"] == "awaiting_confirmation"

        # Address pincode retry works in demo mode via DemoTmsSimulator
        addr_item = next(i for i in list_a if i["awb"] == "DLVDEMO100002")
        r_pin = client_a.post(f"/v1/chat/{addr_item['chat_token']}", json={"text": "411021"})
        assert r_pin.status_code == 200
        assert "411021" in r_pin.json()["replies"][0]
        assert r_pin.json()["state"] == "awaiting_confirmation"

        # Reset wipes ONLY Judge A's workspace back to fresh sample data
        assert client_a.post("/v1/demo/reset").status_code == 200
        after_reset = client_a.get("/v1/conversations").json()["items"]
        a_reset_item = next(i for i in after_reset if i["awb"] == "DLVDEMO100001")
        assert a_reset_item["state"] == "awaiting_confirmation"

        # Expired demo cleanup deletes old demo tenants while preserving real tenant
        with app.state.session_factory() as s:
            demo_tenants = list(
                s.execute(select(Tenant).where(Tenant.name.like("demo-%"))).scalars()
            )
            assert len(demo_tenants) == 2
            demo_tenants[0].created_at = datetime.now(UTC) - timedelta(hours=5)
            s.commit()
            removed = cleanup_expired_demo_tenants(s, ttl_hours=2)
            assert removed == 1
            assert s.get(Tenant, real_tenant_id) is not None
            remaining_real_brands = list(
                s.execute(select(Brand).where(Brand.tenant_id == real_tenant_id)).scalars()
            )
            assert len(remaining_real_brands) == 1


def test_demo_creation_rate_limit(test_settings: Settings) -> None:
    console_api._demo_hits.clear()
    cfg = _demo_settings(test_settings, enabled=True, limit=2)
    engine = make_engine(cfg.database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    engine.dispose()

    app = create_app(cfg, start_workers=False)
    with TestClient(app) as client:
        assert client.post("/v1/auth/demo").status_code == 200
        assert client.post("/v1/auth/demo").status_code == 200
        assert client.post("/v1/auth/demo").status_code == 429
