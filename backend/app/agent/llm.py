"""Tier-1 fast multilingual SLM adapter (Gemini Flash / OpenRouter fallback) with token & INR accounting."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("dellivery.llm")

# Approximate INR pricing per 1M tokens (Gemini 2.5 Flash ~ $0.15/$0.60 -> ~₹13/₹50 per 1M)
INPUT_INR_PER_TOKEN = 13.0 / 1_000_000
OUTPUT_INR_PER_TOKEN = 50.0 / 1_000_000

SYSTEM_PROMPT = """You are an intent classifier for Dellivery's COD NDR rescue assistant.
The customer text has already been PII-redacted (tokens look like ⟦V...:ADDR_1⟧).
Respond ONLY with a single JSON object with keys:
- intent: one of ["reattempt", "address_update", "prepaid", "rto", "opt_out", "close_politely", "redirect", "no_promise", "clarify"]
- language: one of ["en", "hi", "hinglish", "ta"]
- day_offset: integer 0..3 or null (today=0, tomorrow/kal/naalai=1, day after/parso=2)
- slot: one of ["morning", "afternoon", "evening"] or null
- reply_text: optional short polite message in the customer's language ONLY for "redirect" or "clarify" (never promise discounts, refunds, coupons, free delivery, or guaranteed delivery).
Rules:
- If the customer is abusive/angry/insulting (even containing "stop wasting my time"), intent="close_politely".
- If the customer asks for a discount/refund/freebie before buying, intent="no_promise".
- If the customer asks off-topic questions (cricket, weather, phone recommendations), intent="redirect".
- If the customer says they never ordered / cancel / return it, intent="rto".
- If the customer wants to pay online/UPI/prepaid instead of cash, intent="prepaid".
- If the customer explicitly demands we stop messaging/sending SMS/WhatsApp, intent="opt_out".
- If the message mentions a delivery date/slot or unavailable then free later, intent="reattempt".
- If the message gives or corrects an address, house no, landmark, or pincode, intent="address_update".
"""


@dataclass
class LLMClassification:
    intent: str
    language: str
    day_offset: int | None = None
    slot: str | None = None
    reply_text: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_inr: float = 0.0
    provider: str = "heuristic"


def _heuristic_classify(text: str, default_lang: str = "en") -> LLMClassification:
    """Fast zero-cost deterministic fallback when LLM keys are absent or unreachable."""
    t = (text or "").lower()

    # Detect script/language
    lang = default_lang
    if any("\u0b80" <= ch <= "\u0bff" for ch in text):
        lang = "ta"
    elif any("\u0900" <= ch <= "\u097f" for ch in text):
        lang = "hi"
    elif re.search(r"\b(haan|nahi|hai|tha|kal|parso|subah|dopahar|shaam|galat|karo|bhejo|mat|bekaar|kya|mera|aaj|kaun|jeeta|paisa|paise|le\s+lunga|chahiye|nahin|dimaag|band|toh|phir|kar\s+sakta)\b", t):
        lang = "hinglish"
    elif re.search(r"\b(the|is|you|my|wrong|order|delivery|cancel|return|please|yes|no|stop|what|can|this|worst|refund|discount)\b", t):
        lang = "en"

    # Priority order: no_promise -> close_politely -> rto -> prepaid -> redirect -> address_update -> reattempt
    if re.search(r"discount|refund|coupon|voucher|cashback|free\s*bie|%\s*off|chhoot|choot|छूट|रिफंड|तள்ளுபடி|தள்ளுபடி|पैसे\s*वापस|பணம்\s*திரும்ப|कम\s*करो", t):
        return LLMClassification("no_promise", lang, provider="heuristic")

    if re.search(r"useless|idiot|stupid|worst|go\s+to\s+hell|scam|fraud|pathetic|rubbish|bekaar|bekar|dimaag\s+mat|bakwas|pagal|बेकार|परेशान\s+मत|बकवास|மோசமான|முட்டாள்|தொந்தரவு|பயனற்றவர்கள்|தொல்லை|stop\s+wasting", t):
        return LLMClassification("close_politely", lang, provider="heuristic")

    if re.search(r"never\s+ordered|didn'?t\s+order|not\s+ordered|cancel|return|rto|order\s+hi\s+nahi|wapas\s+le|nahi\s+chahiye|रद्द|वापस\s+ले|ऑर्डर\s+नहीं|अब\s+नहीं\s+चाहिए|ஆர்டர்\s+செய்யவில்லை|ரத்து|வேண்டாம்|திருப்பி", t):
        return LLMClassification("rto", lang, provider="heuristic")

    if re.search(r"prepaid|online|upi|gpay|phonepe|paytm|card|link|payment|cash\s+nahi|nakad\s+nahi|नकद\s+नहीं|ऑनलाइन\s+भुगतान|प्रीपेड|ஆன்லைன்|பணம்\s+இல்லை|பிரிபெய்ட்", t):
        return LLMClassification("prepaid", lang, provider="heuristic")

    if re.search(r"cricket|match|score|jeeta|weather|movie|recommend\s+a\s+good|phone\?|phone\s+batao|மேட்ச்|ஜெயித்தார்|मैच|जीता|मौसम|फिल्म", t):
        return LLMClassification("redirect", lang, provider="heuristic")

    if re.search(r"⟦V[^⟧]+:(?:ADDR|LANDMARK|PIN)_|address|flat|house|plot|landmark|pincode|galat\s+hai|missing|पता|मुகவரி|முகவரி|பின்கோடு", t):
        return LLMClassification("address_update", lang, provider="heuristic")

    from app.agent.calendar_ist import extract_day_offset, extract_slot
    off = extract_day_offset(text)
    sl = extract_slot(text)
    if off is not None or sl is not None or re.search(r"re-?attempt|deliver|available|ghar\s+pe|घर\s+पर|கிடைப்பேன்|வீட்டில்", t):
        return LLMClassification("reattempt", lang, day_offset=off, slot=sl, provider="heuristic")

    return LLMClassification("clarify", lang, provider="heuristic")


def _extract_json(raw: str) -> dict[str, Any] | None:
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


async def classify_turn_safe(
    llm_safe_text: str,
    *,
    reason_code: str,
    default_lang: str,
    history_safe: list[dict[str, str]] | None = None,
    use_llm: bool = True,
) -> LLMClassification:
    """
    Classify PII-redacted text. Always falls back cleanly to heuristic classifier if
    keys are absent or provider fails.
    """
    s = get_settings()
    if not use_llm or not s.llm_enabled:
        return _heuristic_classify(llm_safe_text, default_lang)

    user_content = json.dumps(
        {
            "reason_code": reason_code,
            "default_language": default_lang,
            "history": (history_safe or [])[-4:],
            "customer_message": llm_safe_text,
        },
        ensure_ascii=False,
    )

    if s.gemini_api_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{s.llm_model}:generateContent"
            body = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 200},
            }
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.post(url, params={"key": s.gemini_api_key}, json=body)
            if r.status_code == 200:
                data = r.json()
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                usage = data.get("usageMetadata", {})
                in_tok = int(usage.get("promptTokenCount", 180))
                out_tok = int(usage.get("candidatesTokenCount", 60))
                parsed = _extract_json(txt)
                if parsed and parsed.get("intent"):
                    return LLMClassification(
                        intent=str(parsed["intent"]),
                        language=str(parsed.get("language") or default_lang),
                        day_offset=parsed.get("day_offset"),
                        slot=parsed.get("slot"),
                        reply_text=parsed.get("reply_text"),
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cost_inr=in_tok * INPUT_INR_PER_TOKEN + out_tok * OUTPUT_INR_PER_TOKEN,
                        provider="gemini",
                    )
        except Exception as exc:
            logger.warning("Gemini classify failed (%s), using heuristic fallback", type(exc).__name__)

    if s.openrouter_api_key:
        try:
            body = {
                "model": "google/gemini-2.0-flash-001",
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.0,
                "max_tokens": 200,
            }
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {s.openrouter_api_key}"},
                    json=body,
                )
            if r.status_code == 200:
                data = r.json()
                txt = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                in_tok = int(usage.get("prompt_tokens", 180))
                out_tok = int(usage.get("completion_tokens", 60))
                parsed = _extract_json(txt)
                if parsed and parsed.get("intent"):
                    return LLMClassification(
                        intent=str(parsed["intent"]),
                        language=str(parsed.get("language") or default_lang),
                        day_offset=parsed.get("day_offset"),
                        slot=parsed.get("slot"),
                        reply_text=parsed.get("reply_text"),
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cost_inr=in_tok * INPUT_INR_PER_TOKEN + out_tok * OUTPUT_INR_PER_TOKEN,
                        provider="openrouter",
                    )
        except Exception as exc:
            logger.warning("OpenRouter classify failed (%s), using heuristic fallback", type(exc).__name__)

    return _heuristic_classify(llm_safe_text, default_lang)
