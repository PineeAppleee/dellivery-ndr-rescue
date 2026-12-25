from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Brand, Conversation, Message, OptOut, Shipment, Tenant, TimelineEvent
from app.domain.masking import mask_for_llm, unmask_customer_name
from app.domain.rules import (
    detect_script_language,
    is_abusive_message,
    is_clear_confirmation,
    is_clear_denial,
    is_discount_or_refund_request,
    is_opt_out_message,
    is_prompt_injection,
    is_valid_pincode_format,
    today_ist,
    valid_reattempt_dates,
    validate_reattempt,
    violates_no_promise_policy,
)
from app.domain.templates import (
    close_abuse_reply,
    confirm_prompt,
    invalid_date_reply,
    invalid_pincode_reply,
    no_promise_reply,
    normalize_lang,
    opt_out_reply,
    redirect_reply,
    success_reply,
    unresolved_handover_reply,
)
from app.domain.types import ActionType, ConversationState, Intent, Language
from app.integrations.llm import LLMContext, LLMDecision, LLMProvider
from app.integrations.tms_client import TmsClient, TmsError
from app.security import FieldCipher
from app.services.tms_writes import execute_write, prepare_write

logger = logging.getLogger(__name__)


def _estimate_cost(
    settings: Settings, prompt_tokens: int, completion_tokens: int, is_outbound: bool
) -> float:
    tok_cost = (
        prompt_tokens * settings.estimated_input_cost_inr_per_1m / 1_000_000.0
        + completion_tokens * settings.estimated_output_cost_inr_per_1m / 1_000_000.0
    )
    msg_cost = settings.estimated_message_cost_inr if is_outbound else 0.0
    return round(tok_cost + msg_cost, 6)


def _save_agent_reply(
    session: Session,
    conv: Conversation,
    text: str,
    language: Language,
    settings: Settings,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> Message:
    msg = Message(
        conversation_id=conv.id,
        role="agent",
        text=text,
        language=language.value,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        estimated_cost_inr=_estimate_cost(
            settings, prompt_tokens, completion_tokens, is_outbound=True
        ),
    )
    session.add(msg)
    return msg


def _record_opt_out(session: Session, tenant_id: uuid.UUID, shipment: Shipment) -> None:
    shipment.opted_out = True
    if not shipment.customer_phone_hash:
        return
    exists = session.execute(
        select(OptOut).where(
            OptOut.tenant_id == tenant_id,
            OptOut.phone_hash == shipment.customer_phone_hash,
        )
    ).scalar_one_or_none()
    if exists is None:
        session.add(
            OptOut(
                tenant_id=tenant_id,
                phone_hash=shipment.customer_phone_hash,
                source_awb=shipment.awb,
                reason="customer_stop",
            )
        )


def _safe_reply(candidate: str, lang: Language, customer_name: str, fallback: str) -> str:
    text = (candidate or "").strip() or fallback
    text = unmask_customer_name(text, customer_name)
    if violates_no_promise_policy(text):
        return no_promise_reply(lang)
    return text


async def _execute_confirmed_action(
    session: Session,
    conv: Conversation,
    shipment: Shipment,
    action: ActionType,
    payload: dict[str, Any],
    lang: Language,
    tms_client: TmsClient,
    cipher: FieldCipher,
    settings: Settings,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> str:
    write = prepare_write(session, conv, shipment, action, payload)
    ok, resp, err_kind = await execute_write(session, write.id, tms_client, cipher, inline=True)
    if ok:
        payment_link = str(resp["payment_link"]) if resp and resp.get("payment_link") else None
        reply = success_reply(action, payload, lang, payment_link=payment_link)
    else:
        logger.warning(
            "write_not_confirmed awb=%s action=%s err=%s", shipment.awb, action.value, err_kind
        )
        reply = unresolved_handover_reply(lang)
    _save_agent_reply(
        session,
        conv,
        reply,
        lang,
        settings,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )
    session.commit()
    return reply


async def handle_customer_message(
    session: Session,
    conversation_id: uuid.UUID,
    raw_text: str,
    *,
    llm: LLMProvider,
    tms_client: TmsClient,
    cipher: FieldCipher,
    settings: Settings,
) -> list[str]:
    """Process one inbound customer message safely with row-level conversation lock."""
    conv = session.execute(
        select(Conversation).where(Conversation.id == conversation_id).with_for_update()
    ).scalar_one_or_none()
    if conv is None:
        raise LookupError("Conversation not found")

    shipment = session.get(Shipment, conv.shipment_id)
    tenant = session.get(Tenant, conv.tenant_id)
    if shipment is None or tenant is None:
        raise LookupError("Shipment or tenant missing")
    brand = session.get(Brand, shipment.brand_id) if shipment.brand_id else None
    allowed_actions = (
        brand.allowed_actions if brand else ["reattempt", "address_update", "prepaid", "rto"]
    )

    current_lang = normalize_lang(conv.language)
    detected_lang = detect_script_language(raw_text, fallback=current_lang)

    # Always store customer message first (never silence intake for ops visibility)
    session.add(
        Message(
            conversation_id=conv.id,
            role="customer",
            text=raw_text.strip()[:2000],
            language=detected_lang.value,
        )
    )
    session.flush()

    # Terminal quiet states, in-flight writes & human takeover
    if conv.state in (
        ConversationState.OPTED_OUT.value,
        ConversationState.CLOSED_ABUSE.value,
        ConversationState.WRITING.value,
    ):
        session.commit()
        return []
    if conv.human_takeover or conv.state == ConversationState.HUMAN.value:
        # Still honor STOP immediately even during human takeover / unresolved handover
        if is_opt_out_message(raw_text):
            _record_opt_out(session, conv.tenant_id, shipment)
            write = prepare_write(session, conv, shipment, ActionType.OPT_OUT, {})
            await execute_write(session, write.id, tms_client, cipher, inline=True)
            conv.state = ConversationState.OPTED_OUT.value
            conv.human_takeover = False
            conv.outcome_action = ActionType.OPT_OUT.value
            reply = opt_out_reply(detected_lang)
            _save_agent_reply(session, conv, reply, detected_lang, settings)
            session.add(
                TimelineEvent(
                    tenant_id=conv.tenant_id,
                    shipment_id=shipment.id,
                    conversation_id=conv.id,
                    event_type="OPT_OUT_COMPLETED",
                    actor="customer",
                    detail_json={"during_human": True},
                )
            )
            session.commit()
            return [reply]
        session.add(
            TimelineEvent(
                tenant_id=conv.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="CUSTOMER_MESSAGE_DURING_HUMAN",
                actor="customer",
                detail_json={},
            )
        )
        session.commit()
        return []

    conv.language = detected_lang.value
    lang = detected_lang

    # 1. Immediate STOP / opt-out (never asks confirmation, never messages again)
    if is_opt_out_message(raw_text):
        _record_opt_out(session, conv.tenant_id, shipment)
        write = prepare_write(session, conv, shipment, ActionType.OPT_OUT, {})
        await execute_write(session, write.id, tms_client, cipher, inline=True)
        conv.state = ConversationState.OPTED_OUT.value
        conv.outcome_action = ActionType.OPT_OUT.value
        reply = opt_out_reply(lang)
        _save_agent_reply(session, conv, reply, lang, settings)
        session.add(
            TimelineEvent(
                tenant_id=conv.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="OPT_OUT_COMPLETED",
                actor="customer",
                detail_json={},
            )
        )
        session.commit()
        return [reply]

    # 2. Prompt injection guardrail (never forward malicious override attempts to LLM)
    if is_prompt_injection(raw_text):
        reply = redirect_reply(lang)
        _save_agent_reply(session, conv, reply, lang, settings)
        session.add(
            TimelineEvent(
                tenant_id=conv.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="PROMPT_INJECTION_BLOCKED",
                actor="system",
                detail_json={},
            )
        )
        session.commit()
        return [reply]

    # 3. Abuse fast-path (polite close, zero write-back)
    if is_abusive_message(raw_text):
        conv.state = ConversationState.CLOSED_ABUSE.value
        reply = close_abuse_reply(lang)
        _save_agent_reply(session, conv, reply, lang, settings)
        session.add(
            TimelineEvent(
                tenant_id=conv.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="CLOSED_ABUSE",
                actor="agent",
                detail_json={},
            )
        )
        session.commit()
        return [reply]

    # 4. Discount / refund fast-path (never promise, zero write-back)
    if is_discount_or_refund_request(raw_text):
        reply = no_promise_reply(lang)
        _save_agent_reply(session, conv, reply, lang, settings)
        session.add(
            TimelineEvent(
                tenant_id=conv.tenant_id,
                shipment_id=shipment.id,
                conversation_id=conv.id,
                event_type="DISCOUNT_REFUND_REFUSED",
                actor="agent",
                detail_json={},
            )
        )
        session.commit()
        return [reply]

    # 5. Deterministic confirmation / denial when awaiting confirmation
    pending = conv.pending_action_json or {}
    if conv.state == ConversationState.AWAITING_CONFIRMATION.value and pending.get("action"):
        if is_clear_confirmation(raw_text):
            action = ActionType(str(pending["action"]))
            payload = dict(pending.get("payload") or {})
            reply = await _execute_confirmed_action(
                session, conv, shipment, action, payload, lang, tms_client, cipher, settings
            )
            return [reply]
        if is_clear_denial(raw_text):
            conv.pending_action_json = None
            conv.state = ConversationState.OPEN.value
            reply = redirect_reply(lang)
            _save_agent_reply(session, conv, reply, lang, settings)
            session.commit()
            return [reply]

    # 6. Call LLM with PII masked
    customer_name = (
        cipher.decrypt(shipment.customer_name_encrypted) if shipment.customer_name_encrypted else ""
    )
    customer_phone = (
        cipher.decrypt(shipment.customer_phone_encrypted)
        if shipment.customer_phone_encrypted
        else ""
    )
    stored_address = (
        cipher.decrypt(shipment.address_line1_encrypted) if shipment.address_line1_encrypted else ""
    )

    history_rows = list(
        session.execute(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .limit(9)
        ).scalars()
    )
    history = [
        {
            "role": m.role,
            "text": mask_for_llm(
                m.text,
                customer_name=customer_name,
                customer_phone=customer_phone,
                stored_address=stored_address,
            ),
        }
        for m in reversed(history_rows[1:])
    ]
    masked_user = mask_for_llm(
        raw_text,
        customer_name=customer_name,
        customer_phone=customer_phone,
        stored_address=stored_address,
    )
    base_date = today_ist()
    ctx = LLMContext(
        reason_code=shipment.reason_code,
        courier_remark=shipment.courier_remark,
        state=conv.state,
        language=lang,
        city=shipment.address_city,
        allowed_actions=allowed_actions,
        history=history,
        masked_user_message=masked_user,
        valid_dates=[d.isoformat() for d in valid_reattempt_dates(base_date)],
        today_ist_iso=base_date.isoformat(),
    )
    decision: LLMDecision = await llm.decide(ctx)
    lang = decision.language
    conv.language = lang.value
    pt, ct = decision.prompt_tokens, decision.completion_tokens

    if decision.intent == Intent.OPT_OUT:
        _record_opt_out(session, conv.tenant_id, shipment)
        write = prepare_write(session, conv, shipment, ActionType.OPT_OUT, {})
        await execute_write(session, write.id, tms_client, cipher, inline=True)
        conv.state = ConversationState.OPTED_OUT.value
        conv.outcome_action = ActionType.OPT_OUT.value
        reply = opt_out_reply(lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.ABUSE:
        conv.state = ConversationState.CLOSED_ABUSE.value
        reply = close_abuse_reply(lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.DISCOUNT_OR_REFUND:
        reply = no_promise_reply(lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if (
        decision.intent == Intent.CONFIRM
        and conv.state == ConversationState.AWAITING_CONFIRMATION.value
        and pending.get("action")
    ):
        action = ActionType(str(pending["action"]))
        payload = dict(pending.get("payload") or {})
        reply = await _execute_confirmed_action(
            session,
            conv,
            shipment,
            action,
            payload,
            lang,
            tms_client,
            cipher,
            settings,
            prompt_tokens=pt,
            completion_tokens=ct,
        )
        return [reply]

    if (
        decision.intent == Intent.DENY
        and conv.state == ConversationState.AWAITING_CONFIRMATION.value
    ):
        conv.pending_action_json = None
        conv.state = ConversationState.OPEN.value
        reply = _safe_reply(decision.reply, lang, customer_name, redirect_reply(lang))
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.REATTEMPT and "reattempt" in allowed_actions:
        target_date = decision.date
        if not target_date and decision.day_offset is not None:
            target_date = (base_date + timedelta(days=decision.day_offset)).isoformat()
        slot = (decision.slot or "").strip().lower()
        vr = validate_reattempt(target_date or "", slot, base_date=base_date)
        if not vr.ok:
            conv.state = ConversationState.OPEN.value
            reply = invalid_date_reply(vr.error_code or "INVALID_DATE", vr.valid_dates, lang)
            _save_agent_reply(
                session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
            )
            session.add(
                TimelineEvent(
                    tenant_id=conv.tenant_id,
                    shipment_id=shipment.id,
                    conversation_id=conv.id,
                    event_type="REATTEMPT_REJECTED",
                    actor="system",
                    detail_json={"error_code": vr.error_code},
                )
            )
            session.commit()
            return [reply]
        payload = {"date": target_date, "slot": slot, "note": "Customer confirmed via chat"}
        conv.pending_action_json = {"action": ActionType.REATTEMPT.value, "payload": payload}
        conv.state = ConversationState.AWAITING_CONFIRMATION.value
        reply = confirm_prompt(ActionType.REATTEMPT, payload, lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.ADDRESS_UPDATE and "address_update" in allowed_actions:
        draft = dict((conv.pending_action_json or {}).get("draft_address") or {})
        line1 = (decision.line1 or draft.get("line1") or "").strip()
        landmark = (decision.landmark or draft.get("landmark") or "").strip()
        pincode = (decision.pincode or draft.get("pincode") or "").strip()
        city = shipment.address_city

        if not is_valid_pincode_format(pincode):
            conv.pending_action_json = {"draft_address": {"line1": line1, "landmark": landmark}}
            conv.state = ConversationState.OPEN.value
            reply = invalid_pincode_reply(pincode, lang, serviceable=False)
            _save_agent_reply(
                session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
            )
            session.add(
                TimelineEvent(
                    tenant_id=conv.tenant_id,
                    shipment_id=shipment.id,
                    conversation_id=conv.id,
                    event_type="PINCODE_REJECTED_FORMAT",
                    actor="system",
                    detail_json={"pincode_len": len(pincode)},
                )
            )
            session.commit()
            return [reply]

        # Validate pincode serviceability against TMS
        api_key = cipher.decrypt(tenant.tms_key_encrypted)
        try:
            pin_resp = await tms_client.check_pincode(api_key, pincode)
        except TmsError:
            conv.pending_action_json = {
                "draft_address": {"line1": line1, "landmark": landmark, "pincode": pincode}
            }
            reply = unresolved_handover_reply(lang)
            conv.state = ConversationState.HUMAN.value
            conv.unresolved_reason = "Pincode serviceability check failed"
            _save_agent_reply(
                session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
            )
            session.commit()
            return [reply]

        if not pin_resp.get("valid") or not pin_resp.get("serviceable"):
            conv.pending_action_json = {"draft_address": {"line1": line1, "landmark": landmark}}
            conv.state = ConversationState.OPEN.value
            reply = invalid_pincode_reply(pincode, lang, serviceable=False)
            _save_agent_reply(
                session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
            )
            session.add(
                TimelineEvent(
                    tenant_id=conv.tenant_id,
                    shipment_id=shipment.id,
                    conversation_id=conv.id,
                    event_type="PINCODE_UNSERVICEABLE",
                    actor="system",
                    detail_json={"pincode": pincode},
                )
            )
            session.commit()
            return [reply]

        if not line1 or not landmark:
            conv.pending_action_json = {
                "draft_address": {"line1": line1, "landmark": landmark, "pincode": pincode}
            }
            conv.state = ConversationState.OPEN.value
            reply = _safe_reply(decision.reply, lang, customer_name, redirect_reply(lang))
            _save_agent_reply(
                session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
            )
            session.commit()
            return [reply]

        payload = {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
        conv.pending_action_json = {"action": ActionType.ADDRESS_UPDATE.value, "payload": payload}
        conv.state = ConversationState.AWAITING_CONFIRMATION.value
        reply = confirm_prompt(ActionType.ADDRESS_UPDATE, payload, lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.PREPAID and "prepaid" in allowed_actions:
        payload = {"mode": "prepaid"}
        conv.pending_action_json = {"action": ActionType.PREPAID.value, "payload": payload}
        conv.state = ConversationState.AWAITING_CONFIRMATION.value
        reply = confirm_prompt(ActionType.PREPAID, payload, lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    if decision.intent == Intent.RTO and "rto" in allowed_actions:
        payload = {"reason": (decision.rto_reason or "Customer requested return")[:200]}
        conv.pending_action_json = {"action": ActionType.RTO.value, "payload": payload}
        conv.state = ConversationState.AWAITING_CONFIRMATION.value
        reply = confirm_prompt(ActionType.RTO, payload, lang)
        _save_agent_reply(
            session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct
        )
        session.commit()
        return [reply]

    # Off-topic / unclear
    reply = _safe_reply(decision.reply, lang, customer_name, redirect_reply(lang))
    _save_agent_reply(session, conv, reply, lang, settings, prompt_tokens=pt, completion_tokens=ct)
    session.commit()
    return [reply]
