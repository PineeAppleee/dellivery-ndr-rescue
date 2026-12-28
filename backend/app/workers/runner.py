from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Conversation, Message, Tenant, TimelineEvent, TmsWrite
from app.domain.templates import handover_no_reply, normalize_lang, reminder_reply
from app.domain.types import ConversationState
from app.integrations.tms_client import TmsClient, TmsError
from app.security import FieldCipher
from app.services.demo import cleanup_expired_demo_tenants
from app.services.ingest import get_or_create_tenant, ingest_ndr_event
from app.services.tms_writes import recover_pending_writes

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def process_reminders(
    session: Session,
    *,
    reminder_delay_minutes: int = 30,
    handover_delay_minutes: int = 60,
    message_cost_inr: float = 0.80,
    now: datetime | None = None,
) -> tuple[int, int]:
    """Send at most one reminder after inactivity, then hand off to ops."""
    current = now or _utcnow()
    reminder_cutoff = current - timedelta(minutes=reminder_delay_minutes)
    handover_gap = timedelta(minutes=max(1, handover_delay_minutes - reminder_delay_minutes))

    conv_ids = list(
        session.execute(
            select(Conversation.id).where(
                Conversation.state.in_(
                    [ConversationState.OPEN.value, ConversationState.AWAITING_CONFIRMATION.value]
                ),
                Conversation.human_takeover.is_(False),
            )
        ).scalars()
    )
    reminded = 0
    handed_over = 0
    for cid in conv_ids:
        conv = session.execute(
            select(Conversation).where(Conversation.id == cid).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if (
            conv is None
            or conv.human_takeover
            or conv.state
            not in (ConversationState.OPEN.value, ConversationState.AWAITING_CONFIRMATION.value)
        ):
            session.rollback()
            continue

        customer_count = session.execute(
            select(func.count(Message.id)).where(
                Message.conversation_id == conv.id,
                Message.role == "customer",
            )
        ).scalar_one()
        if customer_count == 0:
            reference_ts = _as_utc(conv.created_at)
        elif conv.state == ConversationState.AWAITING_CONFIRMATION.value:
            last_msg_ts = session.execute(
                select(func.max(Message.created_at)).where(Message.conversation_id == conv.id)
            ).scalar_one_or_none()
            reference_ts = (
                _as_utc(last_msg_ts) if last_msg_ts is not None else _as_utc(conv.updated_at)
            )
        else:
            session.rollback()
            continue

        lang = normalize_lang(conv.language)
        if conv.reminder_sent_at is None:
            if reference_ts <= reminder_cutoff:
                conv.reminder_sent_at = current
                session.add(
                    Message(
                        conversation_id=conv.id,
                        role="agent",
                        text=reminder_reply(lang, conv.awb),
                        language=lang.value,
                        estimated_cost_inr=message_cost_inr,
                    )
                )
                session.add(
                    TimelineEvent(
                        tenant_id=conv.tenant_id,
                        shipment_id=conv.shipment_id,
                        conversation_id=conv.id,
                        event_type="REMINDER_SENT",
                        actor="system",
                        detail_json={},
                    )
                )
                session.commit()
                reminded += 1
            else:
                session.rollback()
        elif _as_utc(conv.reminder_sent_at) <= current - handover_gap:
            conv.state = ConversationState.HUMAN.value
            conv.pending_action_json = None
            conv.unresolved_reason = "No customer reply after reminder"
            session.add(
                Message(
                    conversation_id=conv.id,
                    role="system",
                    text=handover_no_reply(lang),
                    language=lang.value,
                )
            )
            session.add(
                TimelineEvent(
                    tenant_id=conv.tenant_id,
                    shipment_id=conv.shipment_id,
                    conversation_id=conv.id,
                    event_type="NO_REPLY_HANDOVER",
                    actor="system",
                    detail_json={},
                )
            )
            session.commit()
            handed_over += 1
        else:
            session.rollback()
    return reminded, handed_over


async def poll_tenant_ndrs(
    session: Session,
    tenant: Tenant,
    tms_client: TmsClient,
    cipher: FieldCipher,
    settings: Settings,
    *,
    max_pages: int = 2,
) -> int:
    api_key = cipher.decrypt(tenant.tms_key_encrypted)
    ingested = 0
    page: int | None = 1
    pages = 0
    while page is not None and pages < max_pages:
        try:
            resp = await tms_client.list_ndrs(api_key, status="open", page=page, per_page=50)
        except TmsError as exc:
            logger.warning("ndr_poll_failed tenant=%s page=%s err=%s", tenant.id, page, exc)
            break
        for event in resp.get("data") or []:
            _, created = ingest_ndr_event(
                session,
                tenant,
                event,
                cipher,
                message_cost_inr=settings.estimated_message_cost_inr,
            )
            if created:
                ingested += 1
        page = resp.get("next_page")
        pages += 1
    return ingested


def has_active_worker_tasks(session: Session) -> bool:
    """Return True if real pending writes or open non-demo conversations need fast polling."""
    pending_write = session.execute(
        select(TmsWrite.id).where(TmsWrite.status.in_(("pending", "in_flight"))).limit(1)
    ).first()
    if pending_write is not None:
        return True
    active_conv = session.execute(
        select(Conversation.id)
        .join(Tenant, Conversation.tenant_id == Tenant.id)
        .where(
            Tenant.name.not_like("demo-%"),
            Conversation.human_takeover.is_(False),
            Conversation.state.in_(
                (ConversationState.OPEN.value, ConversationState.AWAITING_CONFIRMATION.value)
            ),
        )
        .limit(1)
    ).first()
    return active_conv is not None


async def _wait_for_next_tick(
    stop_event: asyncio.Event,
    wake_event: asyncio.Event | None,
    timeout: float,
) -> None:
    if wake_event is None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=timeout)
        return
    stop_task = asyncio.create_task(stop_event.wait())
    wake_task = asyncio.create_task(wake_event.wait())
    try:
        done, pending = await asyncio.wait(
            (stop_task, wake_task),
            timeout=timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        if wake_task in done:
            wake_event.clear()
    finally:
        for task in (stop_task, wake_task):
            if not task.done():
                task.cancel()


async def run_background_workers(
    session_factory: sessionmaker[Session],
    tms_client: TmsClient,
    cipher: FieldCipher,
    settings: Settings,
    stop_event: asyncio.Event,
    wake_event: asyncio.Event | None = None,
) -> None:
    if settings.default_tms_api_key:
        with session_factory() as s:
            get_or_create_tenant(
                s, settings.default_tms_api_key, cipher, name=settings.default_tenant_name
            )

    last_poll = 0.0
    last_reminder = 0.0
    last_demo_cleanup = 0.0
    while not stop_event.is_set():
        now_mono = asyncio.get_running_loop().time()
        active_work = False
        try:
            with session_factory() as s:
                await recover_pending_writes(s, tms_client, cipher)
                active_work = has_active_worker_tasks(s)
        except Exception:
            logger.exception("recover_pending_writes_failed")

        if (now_mono - last_demo_cleanup) >= 600.0:
            last_demo_cleanup = now_mono
            try:
                with session_factory() as s:
                    cleanup_expired_demo_tenants(s, settings.demo_ttl_hours)
            except Exception:
                logger.exception("cleanup_expired_demo_tenants_failed")

        if settings.enable_reminders and (now_mono - last_reminder) >= 30.0:
            last_reminder = now_mono
            try:
                with session_factory() as s:
                    process_reminders(
                        s,
                        reminder_delay_minutes=settings.reminder_delay_minutes,
                        handover_delay_minutes=settings.handover_delay_minutes,
                        message_cost_inr=settings.estimated_message_cost_inr,
                    )
            except Exception:
                logger.exception("process_reminders_failed")

        if settings.enable_poller and (now_mono - last_poll) >= settings.poll_interval_seconds:
            last_poll = now_mono
            try:
                with session_factory() as s:
                    tenants = list(
                        s.execute(select(Tenant).where(Tenant.name.not_like("demo-%"))).scalars()
                    )
                    for t in tenants:
                        await poll_tenant_ndrs(s, t, tms_client, cipher, settings, max_pages=1)
            except Exception:
                logger.exception("poll_ndrs_failed")

        if active_work:
            wait_seconds = 5.0
        elif settings.enable_poller:
            wait_seconds = float(
                min(settings.poll_interval_seconds, settings.worker_idle_poll_seconds)
            )
        else:
            wait_seconds = float(settings.worker_idle_poll_seconds)
        await _wait_for_next_tick(stop_event, wake_event, wait_seconds)
