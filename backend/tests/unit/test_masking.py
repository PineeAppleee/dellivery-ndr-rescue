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
