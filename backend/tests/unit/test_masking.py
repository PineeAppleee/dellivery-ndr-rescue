from __future__ import annotations

from app.domain.masking import mask_for_llm, redact_pii, unmask_customer_name


def test_redact_pii_preserves_pincode() -> None:
    raw = "Call 9876543210 or +91 91234-56789, email a@b.co, Bearer secretToken123, pin 560038"
    out = redact_pii(raw)
    assert "9876543210" not in out
    assert "91234-56789" not in out
    assert "a@b.co" not in out
    assert "secretToken123" not in out
    assert "560038" in out
    assert "[PHONE]" in out
    assert "[EMAIL]" in out


def test_mask_and_unmask_customer_name() -> None:
    masked = mask_for_llm(
        "Customer Kavya Sharma phone 9167021521 old addr 108, Civil Lines",
        customer_name="Kavya Sharma",
        customer_phone="9167021521",
        stored_address="108, Civil Lines",
    )
    assert "Kavya Sharma" not in masked
    assert "9167021521" not in masked
    assert "108, Civil Lines" not in masked
    assert "[CUSTOMER_NAME]" in masked
    assert "[PHONE]" in masked
    assert "[SAVED_ADDRESS]" in masked
    assert unmask_customer_name("Hi [CUSTOMER_NAME]!", "Kavya Sharma") == "Hi Kavya Sharma!"


def test_mask_for_llm_catches_first_name_spaced_phone_and_aadhaar() -> None:
    masked = mask_for_llm(
        "My name is Rajesh and alt phone 987 654 3210, aadhaar 1234 5678 9012, pin 560038",
        customer_name="Rajesh Kumar",
        customer_phone="9999999999",
    )
    assert "Rajesh" not in masked
    assert "987 654 3210" not in masked
    assert "1234 5678 9012" not in masked
    assert "560038" in masked
    assert "[CUSTOMER_NAME]" in masked
    assert "[PHONE]" in masked
    assert "[AADHAAR]" in masked
