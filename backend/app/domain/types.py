from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Language(StrEnum):
    EN = "en"
    HINGLISH = "hinglish"
    HI = "hi"
    TA = "ta"


class ReasonCode(StrEnum):
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"


class ConversationState(StrEnum):
    OPEN = "open"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    WRITING = "writing"
    RESCUED = "rescued"
    RTO = "rto"
    OPTED_OUT = "opted_out"
    CLOSED_ABUSE = "closed_abuse"
    HUMAN = "human"


TERMINAL_STATES = frozenset(
    {
        ConversationState.RESCUED,
        ConversationState.RTO,
        ConversationState.OPTED_OUT,
        ConversationState.CLOSED_ABUSE,
        ConversationState.HUMAN,
    }
)


class ActionType(StrEnum):
    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    OPT_OUT = "opt_out"


class Intent(StrEnum):
    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    OPT_OUT = "opt_out"
    CONFIRM = "confirm"
    DENY = "deny"
    ABUSE = "abuse"
    DISCOUNT_OR_REFUND = "discount_or_refund"
    HUMAN_HELP = "human_help"
    CHANGE_LANGUAGE = "change_language"
    OFF_TOPIC = "off_topic"
    UNCLEAR = "unclear"


class RequestPriority(int):
    WRITE = 0
    CHAT = 1
    POLL = 2


@dataclass(frozen=True)
class PendingAction:
    action: ActionType
    payload: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    error_code: str | None = None
    message: str | None = None
    valid_dates: list[str] = field(default_factory=list)
