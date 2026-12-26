from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.domain.types import ConversationState, Language, ValidationResult

IST = ZoneInfo("Asia/Kolkata")
VALID_SLOTS = frozenset({"morning", "afternoon", "evening"})
AWB_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
_AWB_RE = re.compile(AWB_PATTERN)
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


def is_valid_awb(awb: str) -> bool:
    return bool(_AWB_RE.match((awb or "").strip()))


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
    r"(?:\b\d+\s*%\s*off\b|(?:₹|rs\.?\s*|inr\s*)\d+\s*off\b|\bdiscount\b|\brefund\b|\bcashback\b|"
    r"\bfree\s+(?:delivery|shipping)\b|\bvoucher\b|\bwaive\b|"
    r"छूट|रिफंड|कैशबैक|मुफ़्त\s*डिलीवरी|मुफ्त\s*डिलीवरी|தள்ளுபடி|பணம்\s*திரும்ப|இலவச\s*டெலிவரி)",
    re.IGNORECASE,
)

_REFUSAL_CLAUSE_RE = re.compile(
    r"(?:\b(?:cannot|can't|cant|unable\s+to|not\s+able\s+to|do\s+not|don't|will\s+not|won't)\s+"
    r"(?:offer|give|grant|provide|apply|waive|promise|process|issue)\b|"
    r"\bno\s+(?:discount|refund|cashback|free\s+delivery|free\s+shipping|voucher)s?\b|"
    r"\bnever\s+promise\b|\bnot\s+offer\b|\bnahi\s+(?:de|kar|ho|milega|mil\s+sakta)\b|"
    r"\bnahin\s+de\b|उपलब्ध\s*नहीं|नहीं\s*दे|नहीं\s*कर|वादा\s*नहीं|"
    r"வழங்க\s*முடியாது|கொடுக்க\s*முடியாது|முடியாது)",
    re.IGNORECASE,
)


def violates_no_promise_policy(reply: str) -> bool:
    """Return True if an outbound reply mentions discounts/refunds/free delivery without refusing."""
    if not reply or not _PROMISE_TERM_RE.search(reply):
        return False
    clauses = re.split(r"[.!?।\n;—]+|\s+-\s+|\b(?:but|however|although|though)\b", reply)
    for clause in clauses:
        if not _PROMISE_TERM_RE.search(clause):
            continue
        if not _REFUSAL_CLAUSE_RE.search(clause):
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


_HUMAN_HELP_PATTERNS = (
    re.compile(r"^(?:human|agent|support|ops|help|representative|customer\s+care)$"),
    re.compile(
        r"\b(?:talk|speak|connect)\s+(?:to|me\s+to|with)\s+(?:a\s+)?(?:human|agent|person|representative|support|team|ops)\b"
    ),
    re.compile(
        r"\b(?:human\s+(?:help|support|agent)|real\s+person|agent\s+se\s+baat|support\s+team\s+se\s+baat)\b"
    ),
    re.compile(r"(?:सपोर्ट\s*टीम\s*से\s*बात|इंसान\s*से\s*बात|कस्टमर\s*केयर)"),
    re.compile(r"(?:ஆதரவு\s*குழு|நேரடி\s*உதவி|மனிதருடன்)"),
)


def is_human_help_request(text: str) -> bool:
    norm = _norm(text)
    if not norm:
        return False
    return any(p.search(norm) for p in _HUMAN_HELP_PATTERNS)


_LANG_NEGATION_RE = re.compile(
    r"(?:\b(?:don'?t|do\s+not|cannot|can'?t|not\s+able\s+to|no)\s+"
    r"(?:understand|know|read|speak|want)\s+"
    r"(?:english|hinglish|hindi|tamil|en|hi|ta)\b|"
    r"\b(?:english|hinglish|hindi|tamil)\s+(?:nahi|nahin|samajh\s+nahi)(?:\s+\w+){0,2}|"
    r"(?:தமிழ்|हिंदी|हिन्दी|अंग्रे[ज़ज]ी|इंग्लिश)\s*(?:समझ\s*नहीं|नहीं\s*आत|புரியவில்லை|தெரியாது))",
    re.IGNORECASE,
)

_LANG_PAREN_CODE_RE = re.compile(
    r"\(\s*(?:en|hi|ta|hinglish|english|hindi|tamil)\s*\)",
    re.IGNORECASE,
)

_LANG_NAME_MAP: tuple[tuple[Language, re.Pattern[str]], ...] = (
    (
        Language.HINGLISH,
        re.compile(
            r"(?:^(?:hinglish)$|"
            r"\b(?:in|to|into|use|want|prefer|need|language(?:\s+to|\s+as)?|speak(?:\s+in)?|"
            r"talk(?:\s+in)?|switch(?:\s+to)?|change(?:\s+to)?|reply(?:\s+in)?|chat(?:\s+in)?|"
            r"write(?:\s+in)?|message(?:\s+in)?|send(?:\s+in)?|repeat(?:\s+in)?|"
            r"explain(?:\s+in)?|translate(?:\s+to|\s+into|\s+in)?)\s+hinglish\b|"
            r"\bhinglish\s+(?:mein|me|please|pls|plz|bolo|batao|baat|likho|bhejo|karo|kar\s+do|"
            r"samjhao|chahiye|language)\b|"
            r"हिंग्लिश\s*(?:में|भाषा)?|ஹிங்கிலிஷ்)",
            re.IGNORECASE,
        ),
    ),
    (
        Language.HI,
        re.compile(
            r"(?:^(?:hindi|hi|हिंदी|हिन्दी)$|"
            r"\b(?:in|to|into|use|want|prefer|need|language(?:\s+to|\s+as)?|speak(?:\s+in)?|"
            r"talk(?:\s+in)?|switch(?:\s+to)?|change(?:\s+to)?|reply(?:\s+in)?|chat(?:\s+in)?|"
            r"write(?:\s+in)?|message(?:\s+in)?|send(?:\s+in)?|repeat(?:\s+in)?|"
            r"explain(?:\s+in)?|translate(?:\s+to|\s+into|\s+in)?)\s+(?:hindi|hi)\b|"
            r"\b(?:hindi)\s+(?:mein|me|please|pls|plz|bolo|batao|baat|likho|bhejo|karo|kar\s+do|"
            r"samjhao|chahiye|language)\b|"
            r"(?:हिंदी|हिन्दी)\s*(?:में|भाषा|बोल|लिख|बता)|இந்தியில்)",
            re.IGNORECASE,
        ),
    ),
    (
        Language.TA,
        re.compile(
            r"(?:^(?:tamil|ta|தமிழ்)$|"
            r"\b(?:in|to|into|use|want|prefer|need|language(?:\s+to|\s+as)?|speak(?:\s+in)?|"
            r"talk(?:\s+in)?|switch(?:\s+to)?|change(?:\s+to)?|reply(?:\s+in)?|chat(?:\s+in)?|"
            r"write(?:\s+in)?|message(?:\s+in)?|send(?:\s+in)?|repeat(?:\s+in)?|"
            r"explain(?:\s+in)?|translate(?:\s+to|\s+into|\s+in)?)\s+(?:tamil|ta)\b|"
            r"\b(?:tamil)\s+(?:mein|me|please|pls|plz|bolo|batao|baat|likho|bhejo|karo|kar\s+do|"
            r"samjhao|chahiye|language|la|pesu|pesunga|sollunga)\b|"
            r"तमिल\s*में|தமிழில்|தமிழ்\s*(?:மொழி|பேசு|சொல்லு))",
            re.IGNORECASE,
        ),
    ),
    (
        Language.EN,
        re.compile(
            r"(?:^(?:english|en|इंग्लिश|अंग्रे[ज़ज]ी|ஆங்கிலம்)$|"
            r"\b(?:in|to|into|use|want|prefer|need|language(?:\s+to|\s+as)?|speak(?:\s+in)?|"
            r"talk(?:\s+in)?|switch(?:\s+to)?|change(?:\s+to)?|reply(?:\s+in)?|chat(?:\s+in)?|"
            r"write(?:\s+in)?|message(?:\s+in)?|send(?:\s+in)?|repeat(?:\s+in)?|"
            r"explain(?:\s+in)?|translate(?:\s+to|\s+into|\s+in)?)\s+(?:english|en)\b|"
            r"\b(?:english)\s+(?:mein|me|please|pls|plz|bolo|batao|baat|likho|bhejo|karo|kar\s+do|"
            r"samjhao|chahiye|language)\b|"
            r"(?:अंग्रे[ज़ज]ी|इंग्लिश)\s*(?:में|भाषा|बोल|लिख|बता)|ஆங்கிலத்தில்)",
            re.IGNORECASE,
        ),
    ),
)

_LANG_SWITCH_HINT_RE = re.compile(
    r"\b(?:change|switch|set|use|talk|speak|reply|chat|write|message|repeat|explain|translate)\b"
    r"|\blanguage\b|\benglish\b|\bhindi\b|\bhinglish\b|\btamil\b"
    r"|भाषा|हिंदी|हिन्दी|हिंग्लिश|अंग्रे[ज़ज]ी|इंग्लिश|தமிழ்|தமிழில்|ஆங்கில|இந்தி",
    re.IGNORECASE,
)


def detect_language_switch_request(text: str) -> Language | None:
    """Detect an explicit request to switch chat language (en, hinglish, hi, ta)."""
    raw = (text or "").strip()
    if not raw or not _LANG_SWITCH_HINT_RE.search(raw):
        return None
    # Strip negated mentions like "I don't understand Tamil" and parenthetical codes like "(en)".
    cleaned = _LANG_NEGATION_RE.sub(" ", raw)
    cleaned = _LANG_PAREN_CODE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,!?;:")
    if not cleaned:
        return None
    for lang, pattern in _LANG_NAME_MAP:
        if pattern.search(cleaned):
            return lang
    return None


_ENGLISH_MARKERS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "am",
        "be",
        "i",
        "you",
        "me",
        "my",
        "we",
        "your",
        "this",
        "that",
        "it",
        "please",
        "pls",
        "plz",
        "change",
        "switch",
        "language",
        "english",
        "hindi",
        "tamil",
        "speak",
        "talk",
        "understand",
        "read",
        "repeat",
        "explain",
        "translate",
        "help",
        "can",
        "could",
        "would",
        "should",
        "will",
        "do",
        "does",
        "did",
        "don",
        "dont",
        "not",
        "want",
        "need",
        "know",
        "what",
        "when",
        "where",
        "why",
        "how",
        "who",
        "which",
        "hello",
        "hey",
        "hi",
        "sorry",
        "thanks",
        "thank",
        "deliver",
        "delivery",
        "order",
        "address",
        "wrong",
        "tomorrow",
        "today",
        "morning",
        "afternoon",
        "evening",
        "cancel",
        "return",
        "online",
        "payment",
        "cash",
        "yes",
        "no",
        "send",
        "link",
        "have",
        "has",
    }
)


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
    if fallback != Language.EN and len(words & _ENGLISH_MARKERS) >= 2:
        return Language.EN
    return fallback
