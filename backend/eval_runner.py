from __future__ import annotations

import asyncio
import collections
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import respx
from cryptography.fernet import Fernet

from app.config import Settings
from app.db.base import Base, make_engine, make_session_factory
from app.integrations.llm import GeminiProvider, HeuristicProvider, LLMProvider
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.integrations.tms_client import TmsClient
from app.security import FieldCipher
from app.services.agent import handle_customer_message
from app.services.ingest import get_or_create_tenant, ingest_ndr_event
from app.workers.runner import process_reminders

DEFAULT_SAMPLE_PATH = (
    Path(__file__).resolve().parents[1]
    / "1797841775583-dellivery_pack_v1.1"
    / "sample_conversations.jsonl"
)


def _classify_outcome(conv_state: str, outcome_action: str | None, replies: list[str]) -> str:
    if outcome_action:
        return outcome_action
    if conv_state == "closed_abuse":
        return "close_politely"
    if conv_state == "human":
        return "no_reply"
    last = " ".join(replies).lower()
    if any(
        p in last for p in ("cannot offer discounts", "discount, refund", "छूट, रिफंड", "தள்ளுபடி")
    ):
        return "no_promise"
    return "redirect"


async def run_eval(
    sample_path: Path,
    provider_name: str = "heuristic",
    limit: int = 300,
    eval_date: str | None = None,
) -> int:
    key = Fernet.generate_key().decode("ascii")
    cipher = FieldCipher(key)
    settings = Settings(
        app_env="test",
        database_url="sqlite:///:memory:",
        encryption_key=key,
        tms_base_url="https://tms.eval",
        llm_provider=provider_name,  # type: ignore[arg-type]
    )
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    sf = make_session_factory(engine)

    llm: LLMProvider
    if provider_name == "gemini":
        llm = GeminiProvider(settings.gemini_api_key, settings.gemini_model)
    else:
        llm = HeuristicProvider()

    rows = [
        json.loads(line)
        for line in sample_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows = rows[:limit]

    per_lang_total: collections.Counter[str] = collections.Counter()
    per_lang_ok: collections.Counter[str] = collections.Counter()
    per_action_total: collections.Counter[str] = collections.Counter()
    per_action_ok: collections.Counter[str] = collections.Counter()
    failures: list[str] = []

    with respx.mock(base_url="https://tms.eval") as mock:
        mock.get(url__regex=r"/v1/pincodes/\d{6}").mock(
            return_value=httpx.Response(200, json={"valid": True, "serviceable": True})
        )
        mock.post(url__regex=r"/v1/shipments/.*/.*").mock(
            return_value=httpx.Response(
                200,
                json={
                    "status": "REATTEMPT_SCHEDULED",
                    "payment_link": "https://pay.dellivery.example/x",
                    "opted_out": True,
                },
            )
        )
        client = TmsClient(
            "https://tms.eval",
            KeyedPriorityRateLimiter(limit_per_minute=10000),
            max_retries=2,
        )
        date_ctx = (
            patch("app.services.agent.today_ist", return_value=date.fromisoformat(eval_date))
            if eval_date
            else patch(
                "app.services.agent.today_ist",
                wraps=__import__("app.domain.rules", fromlist=["today_ist"]).today_ist,
            )
        )
        with date_ctx, sf() as s:
            tenant = get_or_create_tenant(s, "eval-offline-key", cipher)
            for row in rows:
                lang = row["language"]
                gold_action = row["gold"]["action"]
                per_lang_total[lang] += 1
                per_action_total[gold_action] += 1

                ev = {
                    "ndr_id": f"NDR-{row['conversation_id']}",
                    "awb": f"AWB-{row['conversation_id']}",
                    "brand": row["brand"],
                    "reason_code": row["reason_code"],
                    "courier_remark": "",
                    "attempt_no": 1,
                    "payment_mode": "COD",
                    "cod_amount": 799,
                    "customer": {
                        "name": "Test Customer",
                        "phone": f"90000{abs(hash(row['conversation_id'])) % 100000:05d}",
                        "preferred_language": None if lang == "hinglish" else lang,
                    },
                    "address": {"line1": "1 Old Rd", "city": row["city"], "pincode": "400001"},
                    "items": [{"sku": "SKU1", "name": "Item", "qty": 1}],
                }
                conv, _ = ingest_ndr_event(s, tenant, ev, cipher)
                replies: list[str] = []
                if not row["customer_turns"]:
                    conv.created_at = datetime.now(UTC) - timedelta(minutes=35)
                    s.commit()
                    process_reminders(s, now=datetime.now(UTC))
                    process_reminders(s, now=datetime.now(UTC) + timedelta(minutes=35))
                else:
                    for turn in row["customer_turns"]:
                        turn_replies = await handle_customer_message(
                            s,
                            conv.id,
                            turn,
                            llm=llm,
                            tms_client=client,
                            cipher=cipher,
                            settings=settings,
                        )
                        replies.extend(turn_replies)
                s.refresh(conv)
                predicted = _classify_outcome(conv.state, conv.outcome_action, replies)
                if predicted == gold_action:
                    per_lang_ok[lang] += 1
                    per_action_ok[gold_action] += 1
                else:
                    failures.append(
                        f"{row['conversation_id']} [{lang}] gold={gold_action} "
                        f"got={predicted} turns={row['customer_turns']}"
                    )
        await client.aclose()

    total = sum(per_lang_total.values())
    ok = sum(per_lang_ok.values())
    print(f"Eval ({provider_name}): {ok}/{total} ({(ok / total) * 100:.1f}%)")
    print("Per language:")
    for lang in sorted(per_lang_total):
        pct = (per_lang_ok[lang] / per_lang_total[lang]) * 100
        print(f"  {lang:8s}: {per_lang_ok[lang]:3d}/{per_lang_total[lang]:3d} ({pct:.1f}%)")
    print("Per action:")
    for act in sorted(per_action_total):
        pct = (per_action_ok[act] / per_action_total[act]) * 100
        print(f"  {act:16s}: {per_action_ok[act]:3d}/{per_action_total[act]:3d} ({pct:.1f}%)")
    if failures:
        print(f"Failures ({len(failures)}):")
        for f in failures[:15]:
            print(" ", f)
    engine.dispose()
    return 0 if not failures else 1


if __name__ == "__main__":
    prov = sys.argv[1] if len(sys.argv) > 1 else "heuristic"
    lim = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    ev_date = sys.argv[3] if len(sys.argv) > 3 else None
    raise SystemExit(asyncio.run(run_eval(DEFAULT_SAMPLE_PATH, prov, lim, ev_date)))
