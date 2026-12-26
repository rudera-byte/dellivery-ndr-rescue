"""Versioned HMAC blind indexes, AES-256-GCM envelopes (kek_version in AAD), and E.164 normalization."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import unicodedata
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

_UNICODE_DIGITS_TRANS = {}


def normalize_digits_len_preserving(text: str) -> str:
    """Per-codepoint Unicode digit mapping preserving exact string length (len(out) == len(raw))."""
    out = []
    for ch in text:
        if ch.isdigit() and not ("0" <= ch <= "9"):
            try:
                out.append(str(unicodedata.digit(ch)))
            except ValueError:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def canonicalize_e164_in(phone: str) -> str | None:
    """Canonicalize an Indian mobile number to E.164 (+91[6-9]\\d{9})."""
    digits = re.sub(r"\D", "", normalize_digits_len_preserving(phone or ""))
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+91{digits[2:]}"
    return None


def versioned_hmac(value: str, version: str, pepper: str) -> str:
    mac = hmac.new(pepper.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{version}:{mac}"


def hash_api_key(api_key: str, version: str | None = None) -> str:
    s = get_settings()
    ver = version or s.key_hash_pepper_version
    pepper = s.get_key_peppers()[ver]
    return versioned_hmac(api_key, ver, pepper)


def all_api_key_hashes(api_key: str) -> list[str]:
    s = get_settings()
    return [versioned_hmac(api_key, ver, pep) for ver, pep in s.get_key_peppers().items()]


def phone_blind_index(phone: str, version: str | None = None) -> str | None:
    e164 = canonicalize_e164_in(phone)
    if not e164:
        return None
    s = get_settings()
    ver = version or s.phone_pepper_version
    pepper = s.get_phone_peppers()[ver]
    return versioned_hmac(e164, ver, pepper)


def all_phone_blind_indexes(phone: str) -> list[str]:
    e164 = canonicalize_e164_in(phone)
    if not e164:
        return []
    s = get_settings()
    return [versioned_hmac(e164, ver, pep) for ver, pep in s.get_phone_peppers().items()]


def _aad_bytes(parts: tuple[str, ...]) -> bytes:
    return "|".join(parts).encode("utf-8")


def encrypt_value(plaintext: str, aad_parts: tuple[str, ...]) -> str:
    """Encrypt with AES-256-GCM, fresh 96-bit IV, and kek_version authenticated in AAD."""
    s = get_settings()
    ver = s.kek_version
    key = s.get_keks()[ver]
    iv = os.urandom(12)
    aad = _aad_bytes((*aad_parts, ver))
    ct = AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), aad)
    return f"{ver}:{base64.b64encode(iv + ct).decode('ascii')}"


def decrypt_value(envelope: str, aad_parts: tuple[str, ...]) -> str:
    """Decrypt a versioned `v<n>:<b64(iv||ct)>` envelope verifying AAD including kek_version."""
    if ":" not in envelope:
        raise ValueError("Invalid ciphertext envelope")
    ver, b64_blob = envelope.split(":", 1)
    s = get_settings()
    keks = s.get_keks()
    if ver not in keks:
        raise KeyError(f"Unknown KEK version: {ver}")
    blob = base64.b64decode(b64_blob)
    iv, ct = blob[:12], blob[12:]
    aad = _aad_bytes((*aad_parts, ver))
    pt = AESGCM(keks[ver]).decrypt(iv, ct, aad)
    return pt.decode("utf-8")


def mask_phone(phone: str) -> str:
    e164 = canonicalize_e164_in(phone)
    if not e164:
        return "****"
    return f"+91******{e164[-4:]}"


def mask_address_summary(line1: str | None, pincode: str | None) -> str:
    pin = pincode or "******"
    if not line1:
        return f"[masked] ({pin})"
    return f"{line1[:4]}*** ({pin})"
