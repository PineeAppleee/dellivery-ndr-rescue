from __future__ import annotations

import re

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?0?[6-9](?:[\s-]?\d){9}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]\d{4}[\s-]\d{4}(?!\d)")
_LONG_DIGIT_RE = re.compile(r"(?<!\d)\d{10,12}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]+")
_API_KEY_RE = re.compile(r"(?i)\b(?:sk|dlv|tms|api)[_-][A-Za-z0-9_\-]{12,}\b")
_GOOGLE_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b")
_NAME_STOPWORDS = frozenset(
    {"the", "and", "for", "with", "not", "you", "your", "from", "are", "sir", "madam"}
)


def redact_pii(text: str) -> str:
    if not text:
        return text
    out = _BEARER_RE.sub("Bearer [REDACTED]", text)
    out = _GOOGLE_API_KEY_RE.sub("[API_KEY]", out)
    out = _API_KEY_RE.sub("[API_KEY]", out)
    out = _EMAIL_RE.sub("[EMAIL]", out)
    out = _AADHAAR_RE.sub("[AADHAAR]", out)
    out = _PHONE_RE.sub("[PHONE]", out)
    out = _LONG_DIGIT_RE.sub("[PHONE]", out)
    return out


def mask_for_llm(
    text: str,
    *,
    customer_name: str = "",
    customer_phone: str = "",
    stored_address: str = "",
) -> str:
    out = text
    if customer_name and len(customer_name.strip()) >= 2:
        full = customer_name.strip()
        out = re.sub(re.escape(full), "[CUSTOMER_NAME]", out, flags=re.IGNORECASE)
        for token in re.findall(r"[A-Za-z]{3,}", full):
            if token.lower() in _NAME_STOPWORDS:
                continue
            out = re.sub(rf"\b{re.escape(token)}\b", "[CUSTOMER_NAME]", out, flags=re.IGNORECASE)
    if customer_phone:
        digits = "".join(ch for ch in customer_phone if ch.isdigit())
        if len(digits) >= 10:
            last10 = digits[-10:]
            out = out.replace(customer_phone, "[PHONE]").replace(last10, "[PHONE]")
    if stored_address and len(stored_address.strip()) >= 4:
        out = re.sub(re.escape(stored_address.strip()), "[SAVED_ADDRESS]", out, flags=re.IGNORECASE)
    return redact_pii(out)


def unmask_customer_name(text: str, customer_name: str) -> str:
    if not text or not customer_name:
        return text
    return text.replace("[CUSTOMER_NAME]", customer_name.strip())
