"""3-Layer Reversible Zero-Leakage PII Vault Proxy (length-preserving, raw-first, abort-on-leak)."""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from typing import Any

from app.crypto import normalize_digits_len_preserving

# Bounded mobile (balanced parens for +91(98765)43210; rejects "(Flat 9876)543210")
MOB_RE = re.compile(
    r"(?<!\d)(?:(?:\+91|\(91\)|91|0)[\s.\-]?)?(?:\([6-9]\d{4}\)[\s.\-]?\d{5}|[6-9](?:[\s.\-]?\d){9})(?!\d)"
)
# STD landlines (balanced STD parens, optional/multiple separators: 022-26543210, 02226543210, 022 2654 3210, (022) 26543210)
LAND_RE = re.compile(r"(?<!\d)(?:\(0[1-9]\d{1,3}\)|0[1-9]\d{1,3})(?:[\s.\-]?\d){6,8}(?!\d)")
# Toll-free numbers (1800/1860)
TF_RE = re.compile(r"(?<!\d)18(?:00|60)(?:[\s.\-]?\d){6,7}(?!\d)")
# Emails
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Strict Indian pincode: non-zero leading digit, optional single literal space (no newlines!)
PINCODE_VALID_RE = re.compile(r"(?<!\d)[1-9]\d{2} ?\d{3}(?!\d)")
PINCODE_CANDIDATE_RE = re.compile(
    r"(?:pincode|pin\s*code|pin|पिनकोड|पिन|பின்கோடு)\s*[:\-]?\s*(\d{4,7})(?!\d)|(?<!\d)(\d{4,7})(?!\d)\s*(?:hai|है)?[.!\s]*$",
    re.IGNORECASE,
)
# Forged placeholder strip
FORGED_TOKEN_RE = re.compile(r"⟦V[a-zA-Z0-9]*:?[A-Z_]*\d*⟧?|\[[A-Z_]+_\d+\]")

# Multilingual address anchors
_ADDR_PREFIX_RE = re.compile(
    r"(?:\b(?:flat|house|plot|shop|office|apt|door|villa|building|room|block|bldg)\s*[#\-]?[a-zA-Z0-9/\-]+|"
    r"\bno\.?\s*[#\-]?\d+[a-zA-Z0-9/\-]*|"
    r"\b[A-Z]-\d{1,4}\b|मकान\s*\d+|வீடு\s*\d+|எண்\s*\d+)",
    re.IGNORECASE,
)
_LANDMARK_MARKER_RE = re.compile(
    r"(?:,?\s*\b(?:near|opp(?:osite)?|behind|next\s+to|beside|landmark)\b\s*[:\-]?\s*|"
    r",?\s*(?:ke\s+paas|ke\s+samne|ke\s+peeche|के\s+पास|के\s+सामने|அருகில்|எதிரில்)\s*[:\-]?\s*)",
    re.IGNORECASE,
)
_ADDR_LEAD_RE = re.compile(
    r"^(?:the\s+)?(?:(?:my\s+)?(?:full\s+|new\s+|correct\s+)?address(?:\s+is|\s+galat\s+hai|\s+wrong)?|"
    r"ghar\s+ka\s+number\s+missing\s+tha|house\s+no(?:\.|\s+is)?\s+missing|"
    r"पता\s+गलत\s+है|முகவரி\s+தவறு)\s*[:.,\-]?\s*",
    re.IGNORECASE,
)

# Minimal Indic-to-Latin transliteration map for Layer-1 fuzzy cross-script name scrubbing
_DEV_MAP = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
    "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y",
    "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ओ": "o",
    "्": "", "ं": "n", "ँ": "n",
}


def translit_indic(text: str) -> str:
    return "".join(_DEV_MAP.get(ch, ch) for ch in text).lower()


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (ca != cb)))
        prev = curr
    return prev[-1]


def _is_valid_landline(match_str: str) -> bool:
    digits = re.sub(r"\D", "", match_str)
    return 10 <= len(digits) <= 11 and digits.startswith("0")


def scrub_phones_and_emails(text: str) -> tuple[str, list[tuple[str, str]]]:
    """
    Replace mobile, STD landline, toll-free, and email spans using strictly
    length-preserving per-codepoint digit mapping (zero index shift!).
    Returns (scrubbed_text, list_of_(slot_type, raw_value)).
    """
    if not text:
        return text, []
    norm = normalize_digits_len_preserving(text)
    spans: list[tuple[int, int, str]] = []

    for m in EMAIL_RE.finditer(text):
        spans.append((m.start(), m.end(), "EMAIL"))
    for m in TF_RE.finditer(norm):
        spans.append((m.start(), m.end(), "TOLLFREE"))
    for m in MOB_RE.finditer(norm):
        # Ensure we didn't bridge a comma or slash
        raw_sub = text[m.start() : m.end()]
        if "," not in raw_sub and "/" not in raw_sub:
            spans.append((m.start(), m.end(), "PHONE"))
    for m in LAND_RE.finditer(norm):
        raw_sub = text[m.start() : m.end()]
        if "," not in raw_sub and "/" not in raw_sub and _is_valid_landline(m.group(0)):
            spans.append((m.start(), m.end(), "LANDLINE"))

    if not spans:
        return text, []

    # Sort & merge overlapping spans (keep earliest/longest)
    spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    merged: list[tuple[int, int, str]] = []
    for s, e, typ in spans:
        if merged and s < merged[-1][1]:
            continue
        merged.append((s, e, typ))

    out = []
    extracted: list[tuple[str, str]] = []
    cursor = 0
    for s, e, typ in merged:
        out.append(text[cursor:s])
        raw_val = text[s:e]
        extracted.append((typ, raw_val))
        out.append(f"[{typ}_SCRUBBED]")
        cursor = e
    out.append(text[cursor:])
    return "".join(out), extracted


def contains_any_pii_pattern(text: str) -> bool:
    """Fast check for mobile, STD landline, toll-free, or email in outbound text."""
    if not text:
        return False
    norm = normalize_digits_len_preserving(text)
    if EMAIL_RE.search(text) or TF_RE.search(norm):
        return True
    for m in MOB_RE.finditer(norm):
        if "," not in text[m.start() : m.end()] and "/" not in text[m.start() : m.end()]:
            return True
    for m in LAND_RE.finditer(norm):
        if _is_valid_landline(m.group(0)):
            return True
    return False


def extract_pincode_candidate(text: str) -> tuple[str | None, str]:
    """
    Returns (candidate_ascii_digits_or_None, status) where status in:
      'valid_format' | 'invalid_format' | 'none'
    Preserves exact 6-digit Indian format (?<!\\d)[1-9]\\d{2} ?\\d{3}(?!\\d) without truncating 7-digit typos.
    """
    norm = normalize_digits_len_preserving(text or "")
    # First check explicit spaced valid pincode
    m_sp = re.search(r"(?<!\d)([1-9]\d{2}) (\d{3})(?!\d)", norm)
    if m_sp:
        return f"{m_sp.group(1)}{m_sp.group(2)}", "valid_format"

    # Check keyword-anchored or trailing 4..7 digit token
    for m in PINCODE_CANDIDATE_RE.finditer(norm):
        cand = m.group(1) or m.group(2)
        if cand:
            if len(cand) == 6 and cand[0] != "0":
                return cand, "valid_format"
            return cand, "invalid_format"

    # Standalone 6-digit Indian pincode fallback
    m6 = PINCODE_VALID_RE.search(norm)
    if m6:
        return m6.group(0).replace(" ", ""), "valid_format"
    return None, "none"


def parse_address_raw_first(text: str) -> dict[str, Any]:
    """
    Raw-first Layer-2 address extraction BEFORE Layer-1 scrubbing (prevents 'Civil Lines' duplication bug).
    Scrubs any embedded mobile/landline/toll-free/email inside captured line1/landmark spans.
    """
    raw = (text or "").strip()
    pin, pin_status = extract_pincode_candidate(raw)
    result: dict[str, Any] = {
        "line1": None,
        "landmark": None,
        "pincode": pin if pin_status == "valid_format" else None,
        "pincode_raw": pin,
        "pincode_status": pin_status,
    }

    # Check if turn has address cues
    has_addr_cue = bool(_ADDR_PREFIX_RE.search(raw) or _LANDMARK_MARKER_RE.search(raw))
    if not has_addr_cue:
        return result

    # Strip leading phrase ("The address is wrong. It is ...", "Address galat hai. ...")
    body = raw
    # Split off first sentence if it's an intro ("Address galat hai.")
    intro_split = re.split(r"(?:[.:]\s+)", body, maxsplit=1)
    if len(intro_split) == 2 and re.search(
        r"wrong|galat|missing|गलत|தவறு|full address|it is", intro_split[0], re.IGNORECASE
    ):
        body = intro_split[1]
    body = _ADDR_LEAD_RE.sub("", body).strip()
    body = re.sub(r"^(?:it\s+is|full\s+address)\s*[:\-]?\s*", "", body, flags=re.IGNORECASE).strip()

    # Remove pincode phrase cleanly from tail before splitting line1 vs landmark
    if pin:
        norm_body = normalize_digits_len_preserving(body)
        # Try keyword + pin
        body_no_pin = re.sub(
            rf",?\s*(?:pincode|pin\s*code|pin|पिनकोड|पिन|பின்கோடு)?\s*[:\-]?\s*{re.escape(pin[:3])}\s?{re.escape(pin[3:])}\s*(?:hai|है)?[.!\s]*$",
            "",
            norm_body,
            flags=re.IGNORECASE,
        )
        if len(body_no_pin) < len(norm_body):
            body = body[: len(body_no_pin)].strip(" ,.")

    # Split landmark marker (handles both "near X" and "X ke paas" / "X அருகில்")
    lm_pre = re.search(
        r",?\s*\b(?:near|opp(?:osite)?|behind|next\s+to|beside|landmark)\b\s*[:\-]?\s*(.+)$",
        body,
        re.IGNORECASE,
    )
    lm_post = re.search(
        r",\s*([^,]+?)\s*(?:ke\s+paas|ke\s+samne|ke\s+peeche|के\s+पास|के\s+सामने|அருகில்|எதிரில்)\s*$",
        body,
        re.IGNORECASE,
    )

    line1 = None
    landmark = None
    if lm_pre:
        line1 = body[: lm_pre.start()].strip(" ,.")
        landmark = lm_pre.group(1).strip(" ,.")
    elif lm_post:
        line1 = body[: lm_post.start()].strip(" ,.")
        landmark = lm_post.group(1).strip(" ,.")
    elif _ADDR_PREFIX_RE.search(body):
        line1 = body.strip(" ,.")

    # Clean trailing "ke paas" / "near" remnants inside landmark
    if landmark:
        landmark, _ = scrub_phones_and_emails(landmark)
        landmark = re.sub(r"\[(?:PHONE|LANDLINE|TOLLFREE|EMAIL)_SCRUBBED\]", "", landmark).strip(" ,.")
    if line1:
        line1, _ = scrub_phones_and_emails(line1)
        line1 = re.sub(r"\[(?:PHONE|LANDLINE|TOLLFREE|EMAIL)_SCRUBBED\]", "", line1).strip(" ,.")

    result["line1"] = line1 or None
    result["landmark"] = landmark or None
    return result


@dataclass
class VaultResult:
    llm_safe_text: str
    nonce: str
    slot_map: dict[str, tuple[str, str]] = field(default_factory=dict)  # token -> (slot_type, raw_value)
    parsed_address: dict[str, Any] = field(default_factory=dict)
    pii_count: int = 0

    def valid_refs_for(self, slot_type: str) -> set[str]:
        return {tok for tok, (st, _) in self.slot_map.items() if st == slot_type}


class PIIVault:
    """3-Layer Reversible PII Vault with CSPRNG nonce tokens and abort-on-leak assertion."""

    def __init__(self, known_phone: str = "", known_name: str = "", known_line1: str = "", known_pin: str = ""):
        self.known_phone = known_phone or ""
        self.known_name = known_name or ""
        self.known_line1 = known_line1 or ""
        self.known_pin = known_pin or ""

    def _known_tokens(self) -> list[tuple[str, str]]:
        toks: list[tuple[str, str]] = []
        if self.known_name:
            for part in re.split(r"\s+", self.known_name.strip()):
                if len(part) >= 4:
                    toks.append(("NAME", part))
        if self.known_line1:
            for part in re.split(r"[,;\s]+", self.known_line1.strip()):
                if len(part) >= 4 and not part.isdigit():
                    toks.append(("ADDR", part))
        if self.known_pin and len(self.known_pin) >= 5:
            toks.append(("PIN", self.known_pin))
        return toks

    def redact_for_llm(self, raw_text: str, nonce: str | None = None) -> VaultResult:
        nonce = nonce or secrets.token_hex(4)
        # Strip user-supplied forged tokens first
        cleaned = FORGED_TOKEN_RE.sub("", raw_text or "")
        slot_map: dict[str, tuple[str, str]] = {}
        counters: dict[str, int] = {}

        def alloc(slot_type: str, value: str) -> str:
            idx = counters.get(slot_type, 1)
            counters[slot_type] = idx + 1
            tok = f"⟦V{nonce}:{slot_type}_{idx}⟧"
            slot_map[tok] = (slot_type, value)
            return tok

        # Layer 2 (raw-first address extraction BEFORE Layer 1 known-entity scrubbing)
        parsed = parse_address_raw_first(cleaned)
        safe = cleaned
        if parsed.get("line1"):
            safe = safe.replace(parsed["line1"], alloc("ADDR", parsed["line1"]))
        if parsed.get("landmark"):
            safe = safe.replace(parsed["landmark"], alloc("LANDMARK", parsed["landmark"]))
        if parsed.get("pincode_raw"):
            p_raw = parsed["pincode_raw"]
            safe = re.sub(
                rf"(?<!\d){re.escape(p_raw[:3])}\s?{re.escape(p_raw[3:])}(?!\d)",
                lambda _m: alloc("PIN", p_raw),
                normalize_digits_len_preserving(safe),
            ) if len(p_raw) == 6 else safe.replace(p_raw, alloc("PIN", p_raw))

        # Layer 2: Scrub remaining mobiles, landlines, toll-free, emails using length-preserving map
        norm = normalize_digits_len_preserving(safe)
        spans: list[tuple[int, int, str]] = []
        for m in EMAIL_RE.finditer(safe):
            spans.append((m.start(), m.end(), "EMAIL"))
        for m in TF_RE.finditer(norm):
            spans.append((m.start(), m.end(), "TOLLFREE"))
        for m in MOB_RE.finditer(norm):
            sub = safe[m.start() : m.end()]
            if "," not in sub and "/" not in sub:
                spans.append((m.start(), m.end(), "PHONE"))
        for m in LAND_RE.finditer(norm):
            sub = safe[m.start() : m.end()]
            if "," not in sub and "/" not in sub and _is_valid_landline(m.group(0)):
                spans.append((m.start(), m.end(), "LANDLINE"))

        if spans:
            spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
            parts: list[str] = []
            cur = 0
            for s, e, typ in spans:
                if s < cur:
                    continue
                parts.append(safe[cur:s])
                parts.append(alloc(typ, safe[s:e]))
                cur = e
            parts.append(safe[cur:])
            safe = "".join(parts)

        # Layer 1: Exact word-boundary known-entity scrubbing (exact matched substring only!)
        for typ, tok_val in self._known_tokens():
            safe = re.sub(
                rf"\b{re.escape(tok_val)}\b",
                lambda m, _t=typ: alloc(_t, m.group(0)),
                safe,
                flags=re.IGNORECASE,
            )

        # Layer 1b: Indic-to-Latin transliteration fuzzy match (len >= 5, Levenshtein <= 1)
        if self.known_name:
            name_latins = [p.lower() for p in self.known_name.split() if len(p) >= 5]
            if name_latins:
                words = re.findall(r"[^\s,.;:!?]+", safe)
                for w in words:
                    if w.startswith("⟦V"):
                        continue
                    wl = translit_indic(w)
                    if len(wl) >= 5 and any(_levenshtein(wl, nl) <= 1 for nl in name_latins):
                        safe = safe.replace(w, alloc("NAME", w))

        return VaultResult(
            llm_safe_text=safe,
            nonce=nonce,
            slot_map=slot_map,
            parsed_address=parsed,
            pii_count=len(slot_map),
        )

    def assert_zero_leak(self, payload_text: str) -> tuple[bool, str | None]:
        """Layer 3 fail-closed leak assertion gate. Returns (is_clean, reason)."""
        if not payload_text:
            return True, None
        if contains_any_pii_pattern(payload_text):
            return False, "phone_or_email_pattern_detected"
        # Known TMS phone exact digits check
        kp_digits = re.sub(r"\D", "", self.known_phone)
        if len(kp_digits) >= 10:
            last10 = kp_digits[-10:]
            if last10 in normalize_digits_len_preserving(payload_text):
                return False, "known_phone_leak"
        # Known full address line1 leak
        if self.known_line1 and len(self.known_line1) >= 6 and self.known_line1.lower() in payload_text.lower():
            return False, "known_address_leak"
        # Known name exact token leak (len >= 5)
        for part in self.known_name.split():
            if len(part) >= 5 and re.search(rf"\b{re.escape(part)}\b", payload_text, re.IGNORECASE):
                return False, "known_name_leak"
        return True, None

    @staticmethod
    def validate_slot_ref(ref: str, nonce: str, expected_type: str, slot_map: dict[str, tuple[str, str]]) -> bool:
        """Validate Tier-1 SLM address_slot_ref against per-request (nonce, slot_type) whitelist."""
        if not ref or not ref.startswith(f"⟦V{nonce}:{expected_type}_"):
            return False
        entry = slot_map.get(ref)
        return entry is not None and entry[0] == expected_type
