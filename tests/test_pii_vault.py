"""Unit tests for Engine C (3-Layer PII Vault, length-preserving mapping, regex edges, AES-GCM AAD)."""
from __future__ import annotations

import pytest

from app.agent.firewall import check_outbound_reply
from app.crypto import decrypt_value, encrypt_value, phone_blind_index
from app.pii.vault import PIIVault, extract_pincode_candidate, parse_address_raw_first, scrub_phones_and_emails


@pytest.mark.parametrize(
    "phone",
    [
        "9876543210",
        "09876543210",
        "+91 98765-43210",
        "+91(98765)43210",
        "987-654-3210",
        "022-26543210",
        "02226543210",
        "022 2654 3210",
        "(022) 26543210",
        "011 2345 6789",
        "1800-123-4567",
        "1800 123 4567",
        "९८७६५४३२१०",
        "help@example.com",
    ],
)
def test_pii_detection_and_scrubbing(phone: str):
    msg = f"Please reach me at {phone} today"
    scrubbed, found = scrub_phones_and_emails(msg)
    assert len(found) >= 1, f"Failed to detect {phone} in {msg}"
    vault = PIIVault(known_phone="9167021521")
    res = vault.redact_for_llm(msg)
    ok, reason = vault.assert_zero_leak(res.llm_safe_text)
    assert ok, f"Leak gate caught {reason} for {res.llm_safe_text}"


def test_bounded_separator_no_false_positive_flat_and_pin():
    for txt in ("Flat 9876, pin 543210", "(Flat 9876)543210"):
        scrubbed, found = scrub_phones_and_emails(txt)
        assert not found, f"False positive phone match on {txt}: {found}"


def test_pincode_strict_boundaries():
    assert extract_pincode_candidate("560 038") == ("560038", "valid_format")
    assert extract_pincode_candidate("Flat 302\n038")[0] is None
    assert extract_pincode_candidate("pincode 060 038")[1] in ("none", "invalid_format")
    assert extract_pincode_candidate("pincode 41102") == ("41102", "invalid_format")
    assert extract_pincode_candidate("pincode 4110211") == ("4110211", "invalid_format")
    assert extract_pincode_candidate("४११०२१") == ("411021", "valid_format")


def test_raw_first_no_civil_lines_corruption():
    vault = PIIVault(known_phone="9167021521", known_name="Kavya Sharma", known_line1="108, Civil Lines", known_pin="400013")
    res = vault.redact_for_llm("Address galat hai. House 14, Civil Lines, near SBI ATM, pincode 400021")
    assert res.parsed_address["line1"] == "House 14, Civil Lines"
    assert res.parsed_address["landmark"] == "SBI ATM"
    assert res.parsed_address["pincode"] == "400021"
    assert "108" not in res.parsed_address["line1"]
    ok, _ = vault.assert_zero_leak(res.llm_safe_text)
    assert ok


def test_embedded_phone_scrubbed_from_landmark():
    parsed = parse_address_raw_first("Flat 302, Shanti Apartments, near SBI ATM 98765 43210, pincode 560038")
    assert "98765" not in (parsed["landmark"] or "")
    assert parsed["pincode"] == "560038"


def test_length_preserving_mapping_with_ligatures():
    vault = PIIVault()
    txt = "ﬁrst ½ call 9876543210"
    res = vault.redact_for_llm(txt)
    assert "9876543210" not in res.llm_safe_text
    assert vault.assert_zero_leak(res.llm_safe_text)[0] is True


def test_aes_gcm_kek_version_in_aad():
    env = encrypt_value("secret-addr", ("t1", "c1", "ADDR_1"))
    assert env.startswith("v1:")
    assert decrypt_value(env, ("t1", "c1", "ADDR_1")) == "secret-addr"
    # Tamper kek_version header -> must fail GCM verification
    tampered = "v2:" + env.split(":", 1)[1]
    with pytest.raises(Exception):
        decrypt_value(tampered, ("t1", "c1", "ADDR_1"))


def test_e164_phone_blind_index_normalization():
    a = phone_blind_index("9167021521")
    b = phone_blind_index("09167021521")
    c = phone_blind_index("+91-91670-21521")
    assert a == b == c and a.startswith("v1:")


def test_firewall_obfuscation_and_template_bypass():
    assert check_outbound_reply("We cannot offer any discount or refund.", is_audited_template=True)[0] is True
    assert check_outbound_reply("We can give you a 10% d\u200biscount!", is_audited_template=False)[0] is False
    assert check_outbound_reply("Special d\u0456scount for you!", is_audited_template=False)[0] is False
    assert check_outbound_reply("I can't offer a discount unless you pay now", is_audited_template=False)[0] is False
    assert check_outbound_reply("Your token is ⟦V1234abcd:PHONE_1⟧", is_audited_template=False)[0] is False
    assert check_outbound_reply("Call 9876543210 for help", is_audited_template=False)[0] is False
