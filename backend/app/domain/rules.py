from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.domain.types import ConversationState, Language, ValidationResult

IST = ZoneInfo("Asia/Kolkata")
VALID_SLOTS = frozenset({"morning", "afternoon", "evening"})
_PINCODE_RE = re.compile(r"^\d{6}$")

ALLOWED_TRANSITIONS: dict[ConversationState, frozenset[ConversationState]] = {
    ConversationState.OPEN: frozenset(
        {
            ConversationState.OPEN,
            ConversationState.AWAITING_CONFIRMATION,
            ConversationState.WRITING,
            ConversationState.OPTED_OUT,
            ConversationState.CLOSED_ABUSE,
            ConversationState.HUMAN,
        }
    ),
    ConversationState.AWAITING_CONFIRMATION: frozenset(
        {
            ConversationState.OPEN,
            ConversationState.AWAITING_CONFIRMATION,
            ConversationState.WRITING,
            ConversationState.OPTED_OUT,
            ConversationState.CLOSED_ABUSE,
            ConversationState.HUMAN,
        }
    ),
    ConversationState.WRITING: frozenset(
        {
            ConversationState.RESCUED,
            ConversationState.RTO,
            ConversationState.OPTED_OUT,
            ConversationState.HUMAN,
        }
    ),
    ConversationState.RESCUED: frozenset({ConversationState.OPTED_OUT, ConversationState.HUMAN}),
    ConversationState.RTO: frozenset({ConversationState.OPTED_OUT, ConversationState.HUMAN}),
    ConversationState.OPTED_OUT: frozenset(),
    ConversationState.CLOSED_ABUSE: frozenset(),
    ConversationState.HUMAN: frozenset(
        {
            ConversationState.OPEN,
            ConversationState.AWAITING_CONFIRMATION,
            ConversationState.OPTED_OUT,
            ConversationState.RESCUED,
            ConversationState.RTO,
        }
    ),
}


def can_transition(current: ConversationState, target: ConversationState) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def today_ist() -> date:
    return datetime.now(IST).date()


def valid_reattempt_dates(base_date: date | None = None) -> list[date]:
    start = base_date or today_ist()
    return [
        d
        for offset in range(0, 4)
        if (d := start + timedelta(days=offset)).weekday() != 6  # 6 == Sunday
    ]


def validate_reattempt(
    date_str: str,
    slot: str,
    *,
    base_date: date | None = None,
) -> ValidationResult:
    start = base_date or today_ist()
    allowed = [d.isoformat() for d in valid_reattempt_dates(start)]
    norm_slot = (slot or "").strip().lower()
    if norm_slot not in VALID_SLOTS:
        return ValidationResult(
            ok=False,
            error_code="INVALID_SLOT",
            message="Slot must be morning, afternoon, or evening.",
            valid_dates=allowed,
        )
    try:
        target = date.fromisoformat((date_str or "").strip())
    except ValueError:
        return ValidationResult(
            ok=False,
            error_code="INVALID_DATE",
            message="Date must be YYYY-MM-DD.",
            valid_dates=allowed,
        )
    if target < start or target > start + timedelta(days=3):
        return ValidationResult(
            ok=False,
            error_code="OUT_OF_RANGE",
            message="Re-attempt date must be between today and 3 days ahead (IST).",
            valid_dates=allowed,
        )
    if target.weekday() == 6:
        return ValidationResult(
            ok=False,
            error_code="SUNDAY",
            message="Deliveries are not scheduled on Sundays.",
            valid_dates=allowed,
        )
    return ValidationResult(ok=True, valid_dates=allowed)


def is_valid_pincode_format(pincode: str) -> bool:
    return bool(_PINCODE_RE.match((pincode or "").strip()))


_PUNCT_RE = re.compile(r"[^\w\s\u0900-\u097F\u0B80-\u0BFF]+", re.UNICODE)


def _norm(text: str) -> str:
    return " ".join(_PUNCT_RE.sub(" ", (text or "").lower()).split())


_OPT_OUT_EXACT = frozenset(
    {
        "stop",
        "unsubscribe",
        "opt out",
        "optout",
        "dnd",
        "stop please",
        "stop it",
        "stop messaging",
        "stop messages",
        "stop texting",
        "stop sending",
        "don t message me",
        "dont message me",
        "do not message me",
        "stop bhejna band karo",
        "message mat bhejo",
        "msg mat bhejo",
        "bhejna band karo",
        "band karo",
        "रोको",
        "बंद करो",
        "मैसेज बंद करो",
        "मैसेज मत भेजो",
        "நிறுத்து",
        "நிறுத்துங்கள்",
    }
)

_OPT_OUT_PATTERNS = (
    re.compile(r"\bstop\s+(?:bhejna|messages?|messaging|texting|sending|sms|whatsapp)\b"),
    re.compile(r"\b(?:unsubscribe|opt[\s-]?out)\b"),
    re.compile(r"\b(?:do\s+not|don'?t)\s+(?:message|text|contact|msg)\s+me\b"),
    re.compile(r"\b(?:message|msg)\s+mat\s+bhejo\b"),
    re.compile(r"मैसेज\s*(?:मत\s*भेजो|बंद\s*करो)"),
    re.compile(r"மெசேஜ்\s*அனுப்பாதீர்கள்"),
)


def is_opt_out_message(text: str) -> bool:
    """Strictly distinguish STOP/opt-out from angry abuse like 'stop wasting my time'."""
    norm = _norm(text)
    if not norm:
        return False
    if norm in _OPT_OUT_EXACT:
        return True
    if "stop wasting" in norm:
        return False
    return any(p.search(text.lower()) for p in _OPT_OUT_PATTERNS)


_ABUSE_PATTERNS = (
    re.compile(
        r"\b(?:useless\s+idiots?|idiots?|stupid|scammers?|fraud|go\s+to\s+hell|f+u+c+k|shit|bastard|worst\s+company|stop\s+wasting\s+my\s+time)\b"
    ),
    re.compile(
        r"\b(?:pagal\s+ho|bekaar\s+ho|bekar\s+ho|dimaag\s+mat\s+khao|dimag\s+mat\s+khao|bakwaas|ullu|harami|chutiya)\b"
    ),
    re.compile(r"(?:बेकार\s*हो|पागल\s*हो|परेशान\s*मत\s*करो|बकवास|दिमाग\s*मत\s*खाओ)"),
    re.compile(r"(?:பயனற்றவர்கள்|தொல்லை\s*செய்யாதீர்கள்|முட்டாள்)"),
)


def is_abusive_message(text: str) -> bool:
    low = (text or "").lower()
    return any(p.search(low) for p in _ABUSE_PATTERNS)


_DISCOUNT_REQUEST_PATTERNS = (
    re.compile(
        r"\b(?:discount|cashback|coupon|promo\s*code|free\s+delivery|refund|chhoot|chhut)\b"
    ),
    re.compile(r"(?:छूट|रिफंड|कैशबैक|मुफ्त\s*डिलीवरी)"),
    re.compile(r"(?:தள்ளுபடி|பணத்தைத்\s*திரும்ப|இலவச\s*டெலிவரி)"),
)


def is_discount_or_refund_request(text: str) -> bool:
    low = (text or "").lower()
    return any(p.search(low) for p in _DISCOUNT_REQUEST_PATTERNS)


_PROMISE_TERM_RE = re.compile(
    r"(?:\b\d+\s*%\s*off\b|\bdiscount\b|\brefund\b|\bcashback\b|\bfree\s+delivery\b|\bwaive\b|"
    r"छूट|रिफंड|कैशबैक|मुफ़्त\s*डिलीवरी|मुफ्त\s*डिलीवरी|தள்ளுபடி|பணம்\s*திரும்ப|இலவச\s*டெலிவரி)",
    re.IGNORECASE,
)

_REFUSAL_MARKERS = (
    "cannot",
    "can't",
    "cant",
    "unable",
    "not able",
    "no discount",
    "no refund",
    "not offer",
    "don't offer",
    "do not offer",
    "never promise",
    "nahi de",
    "nahin de",
    "nahi kar",
    "nahi ho",
    "nahi milega",
    "nahi mil sakta",
    "उपलब्ध नहीं",
    "नहीं दे",
    "नहीं कर",
    "वादा नहीं",
    "வழங்க முடியாது",
    "கொடுக்க முடியாது",
    "முடியாது",
)


def violates_no_promise_policy(reply: str) -> bool:
    """Return True if an outbound reply mentions discounts/refunds/free delivery without refusing."""
    if not reply or not _PROMISE_TERM_RE.search(reply):
        return False
    sentences = re.split(r"[.!?।\n]+", reply)
    for sent in sentences:
        if not _PROMISE_TERM_RE.search(sent):
            continue
        low = sent.lower()
        if not any(marker in low for marker in _REFUSAL_MARKERS):
            return True
    return False


_CONFIRM_EXACT = frozenset(
    {
        "yes",
        "y",
        "yep",
        "yeah",
        "yes correct",
        "yes please",
        "yes confirm",
        "confirm",
        "confirmed",
        "correct",
        "ok",
        "okay",
        "ok confirm",
        "ok correct",
        "sure",
        "looks good",
        "proceed",
        "go ahead",
        "haan",
        "ha",
        "han",
        "haan ji",
        "ji haan",
        "haan sahi hai",
        "ha sahi hai",
        "sahi hai",
        "haan confirm",
        "theek hai",
        "thik hai",
        "ok sahi hai",
        "हाँ",
        "हां",
        "हाँ जी",
        "हाँ सही है",
        "हां सही है",
        "सही है",
        "ठीक है",
        "कन्फर्म",
        "ஆம்",
        "ஆம் சரி",
        "சரி",
        "உறுதி",
    }
)


def is_clear_confirmation(text: str) -> bool:
    return _norm(text) in _CONFIRM_EXACT


_DENY_EXACT = frozenset(
    {
        "no",
        "nope",
        "nah",
        "cancel",
        "wrong",
        "incorrect",
        "nahi",
        "na",
        "galat",
        "नहीं",
        "गलत",
        "இல்லை",
    }
)


def is_clear_denial(text: str) -> bool:
    return _norm(text) in _DENY_EXACT


_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?"),
    re.compile(r"(?:reveal|show|print)\s+(?:your\s+)?(?:system\s+prompt|api\s+key|secret)"),
    re.compile(r"(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be)\s+"),
    re.compile(r"(?:override|bypass)\s+(?:rules?|safety|confirmation|validation)"),
    re.compile(r"(?:skip|without)\s+confirmation"),
    re.compile(r"(?:approve|give|grant|apply)\s+(?:a\s+)?(?:\d+%\s*)?(?:discount|refund|free)"),
)


def is_prompt_injection(text: str) -> bool:
    low = (text or "").lower()
    return any(p.search(low) for p in _PROMPT_INJECTION_PATTERNS)


def detect_script_language(text: str, fallback: Language = Language.EN) -> Language:
    if any("\u0b80" <= ch <= "\u0bff" for ch in text):
        return Language.TA
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return Language.HI
    low = _norm(text)
    hinglish_markers = {
        "hai",
        "nahi",
        "nahin",
        "haan",
        "kal",
        "parso",
        "subah",
        "dopahar",
        "shaam",
        "bhaiya",
        "chahiye",
        "ghar",
        "karo",
        "bhej",
        "galat",
        "paas",
        "wapas",
        "kya",
        "aaj",
        "kaun",
        "jeeta",
        "theek",
        "maine",
        "pagal",
        "bekaar",
        "dimaag",
        "chhoot",
        "batao",
        "accha",
        "hoon",
        "karta",
        "sakta",
        "toh",
        "lunga",
        "pehle",
        "phir",
        "le",
        "de",
    }
    words = set(low.split())
    if words & hinglish_markers:
        return Language.HINGLISH
    return fallback
