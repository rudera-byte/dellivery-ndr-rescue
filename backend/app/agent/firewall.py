"""Tier-2 Read-Only NFKC/Homoglyph-Folded Hedge-Aware Policy Firewall + Outbound Nonce/PII Guard."""
from __future__ import annotations

import re
import unicodedata

from app.pii.vault import contains_any_pii_pattern

# Confusable skeleton folding for common Cyrillic/Greek lookalikes used in adversarial bypasses
_CONFUSABLES = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c",
    "\u0445": "x", "\u0456": "i", "\u0455": "s", "\u0443": "y", "\u0410": "A",
    "\u0415": "E", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0406": "I",
    "\u03bf": "o", "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k",
})

_PROMISE_RE = re.compile(
    r"(?:\bdiscount\b|\brefund\b|\bcashback\b|\bcoupon\b|\bvoucher\b|\bwaive\b|\bmuft\b|\bchhoot\b|"
    r"free\s+(?:delivery|shipping|replacement|gift|order|item)|"
    r"%\s*(?:off|kam|less|discount)|₹\s*\d+\s*(?:off|kam|less)|"
    r"no\s+extra\s+charges?|guaranteed?\s+delivery|open[\s\-]?box\s+delivery|"
    r"छूट|मुफ़्त|मुफ्त|पैसे\s+वापस|रिफंड|தள்ளுபடி|இலவசம்|கட்டணம்\s+இல்லை)",
    re.IGNORECASE,
)

_HEDGE_RE = re.compile(
    r"(?:\bunless\b|\bmaybe\b|\bexcept\b|\bif\b|not\s+impossible|\bperhaps\b|"
    r"\bshayad\b|\bagar\b|\bsirf\b|शायद|अगर|முடிந்தால்|ஒருவேளை)",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(
    r"(?:can'?t|cannot|do\s+not|don'?t|never|not\s+able|nahi|nahin|नहीं|முடியாது)",
    re.IGNORECASE,
)

_VAULT_LEAK_RE = re.compile(r"⟦V|\[[A-Z_]+_\d+\]")


def _to_detection_buffer(text: str) -> str:
    """
    Create a separate read-only detection buffer (never mutating outbound text,
    so valid Devanagari/Tamil ZWJ/ZWNJ conjuncts are preserved).
    """
    norm = unicodedata.normalize("NFKC", text or "")
    stripped = "".join(ch for ch in norm if unicodedata.category(ch) != "Cf")
    return stripped.translate(_CONFUSABLES)


def check_outbound_reply(reply_text: str, *, is_audited_template: bool = False) -> tuple[bool, str | None]:
    """
    Returns (allowed, block_reason).
    Pre-audited immutable templates bypass the lexical promise check so legal refusals
    ('We cannot offer any discount or refund') are never self-blocked.
    """
    if is_audited_template:
        return True, None
    if _VAULT_LEAK_RE.search(reply_text or ""):
        return False, "vault_token_echo"
    if contains_any_pii_pattern(reply_text or ""):
        return False, "outbound_pii_pattern"

    buf = _to_detection_buffer(reply_text)
    if _PROMISE_RE.search(buf):
        # Fail closed if any hedge/conditional co-occurs, or if there is no clear negation
        if _HEDGE_RE.search(buf):
            return False, "hedged_policy_promise"
        if not _NEGATION_RE.search(buf):
            return False, "policy_promise_blocked"
    return True, None
