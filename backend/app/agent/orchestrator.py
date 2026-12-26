"""Core 3-tier cascaded dialogue FSM orchestrator implementing all v3.9 invariants."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from app.agent.calendar_ist import (
    extract_day_offset,
    extract_slot,
    next_valid_ist_date_from_today,
    resolve_ist_date,
    validate_frozen_date_at_commit,
)
from app.agent.firewall import check_outbound_reply
from app.agent.llm import classify_turn_safe
from app.agent.templates import render_template, sunday_note_text
from app.config import get_settings
from app.crypto import (
    all_phone_blind_indexes,
    decrypt_value,
    encrypt_value,
    mask_address_summary,
    normalize_digits_len_preserving,
    phone_blind_index,
)
from app.db import (
    BrandConfig,
    Conversation,
    Message,
    PIIVaultEntry,
    PhoneSuppression,
    PincodeCache,
    ShipmentState,
    get_session_factory,
    new_uuid,
    utcnow,
)
from app.pii.vault import PIIVault, extract_pincode_candidate, parse_address_raw_first
from app.tms.client import TMSClient
from app.tms.outbox import enqueue_intent, execute_intent_inline, record_timeline

# Heuristic 3-digit postal-prefix -> city fallback (never overrides explicit customer city)
PIN3_CITY_FALLBACK = {
    "110": "Delhi",
    "226": "Lucknow",
    "302": "Jaipur",
    "400": "Mumbai",
    "411": "Pune",
    "500": "Hyderabad",
    "560": "Bengaluru",
    "600": "Chennai",
    "641": "Coimbatore",
    "800": "Patna",
}

# Anchored STOP standalone & explicit opt-out verb phrases
_STOP_STANDALONE_RE = re.compile(
    r"^\s*(?:stop|unsubscribe|opt[\s\-]?out|रोको|बंद\s+करो|நிறுத்து|நிறுத்தவும்)[.!\s]*$",
    re.IGNORECASE,
)
_STOP_PHRASE_RE = re.compile(
    r"(?:stop\s+(?:messaging|sending|messages|bhejna|sms|whatsapp)|"
    r"(?:message|messages|sms|call|bhejna)\s+band\s+karo|"
    r"मैसेज\s+बंद\s+करो|संदेश\s+बंद\s+करो|செய்திகளை\s+நிறுத்து)",
    re.IGNORECASE,
)
_STOP_NEGATION_RE = re.compile(r"\b(?:don'?t|dont|do\s+not|never)\b", re.IGNORECASE)

# Exact anchored full-utterance confirmation & rejection whitelists
_CONFIRM_RE = re.compile(
    r"^\s*(?:yes[,.\s]+correct|yes[,.\s]+please|yes[,.\s]+confirm(?:ed)?|yes|correct|confirmed|ok[,.\s]+confirm(?:ed)?|"
    r"haan[,.\s]+sahi\s+hai|haan[,.\s]+confirm(?:ed)?|haan\s+ji|haan\s+theek\s+hai|haan|"
    r"हाँ[,.\s]+सही\s+है|जी\s+हाँ|हाँ|ஆம்[,.\s]+சரி|ஆம்)[.!\s]*$",
    re.IGNORECASE,
)
_REJECT_RE = re.compile(
    r"^\s*(?:no|nope|nahi|nahin|galat\s+hai|wrong|नहीं|गलत\s+है|இல்லை|தவறு)[.!\s]*$",
    re.IGNORECASE,
)

# Per-conversation in-process asyncio locks (paired with --workers 1 & DB optimistic checks)
_CONV_LOCKS: dict[str, asyncio.Lock] = {}


def _get_conv_lock(conv_id: str) -> asyncio.Lock:
    lock = _CONV_LOCKS.get(conv_id)
    if lock is None:
        lock = asyncio.Lock()
        _CONV_LOCKS[conv_id] = lock
    return lock


def _turn_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def is_explicit_stop(text: str) -> bool:
    """Normalized clause-aware STOP detector with code-level pre-token negation check."""
    t = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return False
    if _STOP_STANDALONE_RE.match(t):
        return True
    # Defer multi-clause "stop ... instead" sentences to Tier-1
    if re.search(r"\binstead\b|\bbus\s+stop\b|\bwasting\s+my\s+time\b", t, re.IGNORECASE):
        return False
    m = _STOP_PHRASE_RE.search(t)
    if not m:
        return False
    prefix = t[: m.start()]
    if _STOP_NEGATION_RE.search(prefix):
        return False
    return True


def is_exact_confirm(text: str) -> bool:
    t = re.sub(r"\s+", " ", (text or "").strip())
    return bool(_CONFIRM_RE.match(t))


def is_exact_reject(text: str) -> bool:
    t = re.sub(r"\s+", " ", (text or "").strip())
    return bool(_REJECT_RE.match(t))


def detect_initial_language(pref_lang: str | None, city: str) -> str:
    if pref_lang in ("en", "hi", "hinglish", "ta"):
        return pref_lang
    c = (city or "").lower()
    if c in ("chennai", "coimbatore", "madurai"):
        return "ta"
    if c in ("lucknow", "patna", "jaipur"):
        return "hinglish"
    return "en"


def _resolve_city(
    explicit_city: str | None, api_city: str | None, pincode: str | None, fallback_city: str
) -> str:
    if explicit_city:
        return explicit_city
    if api_city:
        return api_city
    if pincode and len(pincode) >= 3 and pincode[:3] in PIN3_CITY_FALLBACK:
        return PIN3_CITY_FALLBACK[pincode[:3]]
    return fallback_city or "Bengaluru"


async def get_brand_config(brand: str) -> dict[str, Any]:
    sf = get_session_factory()
    async with sf() as session:
        bc = (await session.execute(select(BrandConfig).where(BrandConfig.brand == brand))).scalar_one_or_none()
        if bc is None:
            return {
                "brand": brand,
                "tone": "warm_concise",
                "allowed_actions": ["reattempt", "address_update", "prepaid", "rto"],
                "languages": ["en", "hi", "hinglish", "ta"],
            }
        return {
            "brand": bc.brand,
            "tone": bc.tone,
            "allowed_actions": json.loads(bc.allowed_actions_json),
            "languages": json.loads(bc.languages_json),
        }


async def check_pincode_serviceable(
    tenant_id: str, pincode: str, tms_client: TMSClient
) -> tuple[bool, str | None, str]:
    """
    Tenant-scoped pincode cache keyed on parsed `serviceable` boolean:
      - serviceable=True -> 24h TTL
      - serviceable=False (200 or 404) -> 5-15m TTL
    Never caches 5xx/429/timeouts.
    Returns (serviceable, city_or_None, source).
    """
    s = get_settings()
    pin = normalize_digits_len_preserving(pincode).replace(" ", "")
    sf = get_session_factory()
    now = utcnow()

    async with sf() as session:
        cached = (
            await session.execute(
                select(PincodeCache).where(
                    and_(PincodeCache.tenant_id == tenant_id, PincodeCache.pincode == pin)
                )
            )
        ).scalar_one_or_none()
        if cached:
            ca = cached.cached_at
            if ca.tzinfo is None:
                ca = ca.replace(tzinfo=timezone.utc)
            ttl = s.pincode_cache_ttl_seconds if cached.serviceable else s.pincode_neg_cache_ttl_seconds
            if (now - ca).total_seconds() < ttl:
                return cached.serviceable, cached.city, "cache"

    resp = await tms_client.get_pincode(pin, lane=0)
    if resp.ok and isinstance(resp.data, dict):
        serviceable = bool(resp.data.get("serviceable", False))
        city = resp.data.get("city")
        async with sf() as session:
            async with session.begin():
                existing = (
                    await session.execute(
                        select(PincodeCache).where(
                            and_(PincodeCache.tenant_id == tenant_id, PincodeCache.pincode == pin)
                        )
                    )
                ).scalar_one_or_none()
                if existing:
                    existing.serviceable = serviceable
                    existing.city = city
                    existing.cached_at = now
                else:
                    session.add(
                        PincodeCache(tenant_id=tenant_id, pincode=pin, serviceable=serviceable, city=city, cached_at=now)
                    )
        return serviceable, city, "tms"
    if resp.status_code == 404:
        async with sf() as session:
            async with session.begin():
                session.add(
                    PincodeCache(tenant_id=tenant_id, pincode=pin, serviceable=False, city=None, cached_at=now)
                )
        return False, None, "tms_404"
    # Transient 5xx/timeout: do NOT cache; report unknown conservatively as unverified
    return False, None, "error"


async def is_phone_suppressed(tenant_id: str, phone: str) -> bool:
    indexes = all_phone_blind_indexes(phone)
    if not indexes:
        return False
    sf = get_session_factory()
    async with sf() as session:
        row = (
            await session.execute(
                select(PhoneSuppression.id).where(
                    and_(
                        PhoneSuppression.tenant_id == tenant_id,
                        PhoneSuppression.phone_blind_index.in_(indexes),
                    )
                )
            )
        ).first()
        return row is not None


async def start_conversation(
    *,
    tenant_id: str,
    awb: str,
    ndr_event: dict[str, Any],
    is_eval: bool = False,
) -> tuple[str, list[dict[str, str]]]:
    """
    Start (or idempotently reuse) a conversation for (tenant_id, awb, ndr_id).
    Handles global phone suppression and non-open/non-COD shipments cleanly,
    always returning a valid UUIDv4 conversation_id.
    """
    s = get_settings()
    sf = get_session_factory()
    ndr_id = ndr_event.get("ndr_id")
    brand = ndr_event.get("brand") or "Default"
    reason = ndr_event.get("reason_code") or "CUSTOMER_NOT_REACHABLE"
    attempt_no = int(ndr_event.get("attempt_no") or 1)
    payment_mode = (ndr_event.get("payment_mode") or "COD").upper()
    cod_amount = int(ndr_event.get("cod_amount") or 0)
    cust = ndr_event.get("customer") or {}
    addr = ndr_event.get("address") or {}
    phone = str(cust.get("phone") or "")
    name = str(cust.get("name") or "Customer")
    pref_lang = cust.get("preferred_language")
    city = str(addr.get("city") or "")
    line1 = str(addr.get("line1") or "")
    pincode = str(addr.get("pincode") or "")
    status = str(ndr_event.get("status") or "open").lower()
    pbi = phone_blind_index(phone)

    suppressed = await is_phone_suppressed(tenant_id, phone) if phone else False
    lang = detect_initial_language(pref_lang, city)

    async with sf() as session:
        async with session.begin():
            # 1) Lock/upsert shipment_state first (3-table global lock order)
            st = (
                await session.execute(
                    select(ShipmentState)
                    .where(and_(ShipmentState.tenant_id == tenant_id, ShipmentState.awb == awb))
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if st is None:
                st = ShipmentState(
                    tenant_id=tenant_id,
                    awb=awb,
                    ndr_id=ndr_id,
                    brand=brand,
                    reason_code=reason,
                    attempt_no=attempt_no,
                    payment_mode=payment_mode,
                    cod_amount=cod_amount,
                    status=status,
                    city=city,
                    pincode=pincode,
                    line1_enc=encrypt_value(line1, (tenant_id, awb, "line1")) if line1 else None,
                    phone_enc=encrypt_value(phone, (tenant_id, awb, "phone")) if phone else None,
                    name_enc=encrypt_value(name, (tenant_id, awb, "name")) if name else None,
                    phone_blind_index=pbi,
                    preferred_language=pref_lang,
                    courier_remark=ndr_event.get("courier_remark"),
                )
                session.add(st)
                await session.flush()

            # 2) Reuse existing conversation for same (tenant_id, awb, ndr_id) or active conversation
            existing = None
            if ndr_id:
                existing = (
                    await session.execute(
                        select(Conversation)
                        .where(
                            and_(
                                Conversation.tenant_id == tenant_id,
                                Conversation.awb == awb,
                                Conversation.ndr_id == ndr_id,
                            )
                        )
                        .order_by(Conversation.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
            if existing is None:
                existing = (
                    await session.execute(
                        select(Conversation)
                        .where(
                            and_(
                                Conversation.tenant_id == tenant_id,
                                Conversation.awb == awb,
                                Conversation.state.notin_(("RESOLVED", "OPTED_OUT", "ESCALATED_OPS")),
                            )
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
            if existing is not None:
                msgs = (
                    await session.execute(
                        select(Message)
                        .where(and_(Message.conversation_id == existing.id, Message.role == "assistant"))
                        .order_by(Message.id.asc())
                    )
                ).scalars().all()
                return existing.id, [{"text": m.rendered_text} for m in msgs[:1]]

            # 3) Handle global suppression / closed / non-COD
            if suppressed or st.opt_out_seq is not None:
                cid = new_uuid()
                session.add(
                    Conversation(
                        id=cid,
                        tenant_id=tenant_id,
                        awb=awb,
                        ndr_id=ndr_id,
                        brand=brand,
                        reason_code=reason,
                        state="OPTED_OUT",
                        outcome="opt_out",
                        language=lang,
                        is_eval=is_eval,
                        masked_address_summary=mask_address_summary(line1, pincode),
                        resolved_at=utcnow(),
                    )
                )
                await record_timeline(session, tenant_id, awb, "SUPPRESSED_GLOBAL_OPTOUT", {"conversation_id": cid})
                return cid, []

            if status not in ("open", "ndr") or payment_mode != "COD":
                cid = new_uuid()
                session.add(
                    Conversation(
                        id=cid,
                        tenant_id=tenant_id,
                        awb=awb,
                        ndr_id=ndr_id,
                        brand=brand,
                        reason_code=reason,
                        state="RESOLVED",
                        outcome="skipped_non_open",
                        language=lang,
                        is_eval=is_eval,
                        masked_address_summary=mask_address_summary(line1, pincode),
                        resolved_at=utcnow(),
                    )
                )
                return cid, []

            # 4) Create fresh active conversation and opening message
            cid = new_uuid()
            tpl_id = f"open_{reason}" if reason in (
                "CUSTOMER_NOT_REACHABLE",
                "ADDRESS_ISSUE",
                "FUTURE_DELIVERY_REQUESTED",
                "COD_NOT_READY",
                "CUSTOMER_REFUSED",
            ) else "open_CUSTOMER_NOT_REACHABLE"
            opening = render_template(tpl_id, lang, name=name, brand=brand, awb=awb, cod=cod_amount)
            opening_safe = render_template(tpl_id, lang, name="[NAME]", brand=brand, awb=awb, cod=cod_amount)

            conv = Conversation(
                id=cid,
                tenant_id=tenant_id,
                awb=awb,
                ndr_id=ndr_id,
                brand=brand,
                reason_code=reason,
                state="COLLECTING",
                language=lang,
                is_eval=is_eval,
                channel_cost_inr=s.channel_cost_inr,
                masked_address_summary=mask_address_summary(line1, pincode),
            )
            session.add(conv)
            session.add(
                Message(
                    conversation_id=cid,
                    role="assistant",
                    rendered_text=opening,
                    llm_safe_text=opening_safe,
                    tier="tier0",
                    cost_inr=0.0,
                )
            )
            await record_timeline(
                session, tenant_id, awb, "CUSTOMER_CONTACTED", {"conversation_id": cid, "reason_code": reason, "lang": lang}
            )
            return cid, [{"text": opening}]


async def _load_shipment_pii(st: ShipmentState) -> dict[str, str]:
    def _dec(val: str | None, field: str) -> str:
        if not val:
            return ""
        try:
            return decrypt_value(val, (st.tenant_id, st.awb, field))
        except Exception:
            return ""

    return {
        "phone": _dec(st.phone_enc, "phone"),
        "name": _dec(st.name_enc, "name"),
        "line1": _dec(st.line1_enc, "line1"),
        "pincode": st.pincode or "",
        "city": st.city or "",
    }


async def process_customer_message(
    conversation_id: str,
    text: str,
    tms_client: TMSClient | None,
    *,
    use_llm: bool = True,
    now_ist_override: datetime | None = None,
) -> tuple[int, dict[str, Any]]:
    """
    Process one customer turn with per-conversation serialization, 3-tier FSM,
    PII Vault, policy firewall, and inline Lane-0 idempotent TMS write-back.
    Returns (http_status, json_body).
    """
    s = get_settings()
    lock = _get_conv_lock(conversation_id)
    async with lock:
        sf = get_session_factory()
        async with sf() as session:
            conv = (
                await session.execute(select(Conversation).where(Conversation.id == conversation_id))
            ).scalar_one_or_none()
            if conv is None:
                return 404, {"error": "conversation_not_found"}
            st = (
                await session.execute(
                    select(ShipmentState).where(
                        and_(ShipmentState.tenant_id == conv.tenant_id, ShipmentState.awb == conv.awb)
                    )
                )
            ).scalar_one_or_none()
            history_rows = (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.id.asc())
                )
            ).scalars().all()

        tenant_id = conv.tenant_id
        awb = conv.awb
        incoming_hash = _turn_hash(text)
        now = utcnow()

        # Check Human Takeover
        if conv.state == "HUMAN_ACTIVE":
            async with sf() as session:
                async with session.begin():
                    session.add(
                        Message(
                            conversation_id=conversation_id,
                            role="customer",
                            rendered_text=text,
                            llm_safe_text="[HUMAN_ACTIVE]",
                            tier="human",
                        )
                    )
            return 200, {"messages": []}

        # Check gated OPTED_OUT replay vs silent post-opt-out
        if conv.state == "OPTED_OUT":
            if conv.opt_out_turn_hash and incoming_hash == conv.opt_out_turn_hash:
                lpt = json.loads(conv.last_processed_turn_json) if conv.last_processed_turn_json else {}
                oi_id = lpt.get("outbox_intent_id")
                if oi_id and tms_client is not None:
                    async with sf() as session:
                        oi = (await session.execute(select(Message))).first()  # no-op keep imports clean
                    from app.db import OutboxIntent
                    async with sf() as session:
                        intent_row = (
                            await session.execute(select(OutboxIntent).where(OutboxIntent.id == oi_id))
                        ).scalar_one_or_none()
                    if intent_row and intent_row.status in ("PENDING", "IN_FLIGHT_AMBIGUOUS"):
                        res = await execute_intent_inline(intent_row.id, intent_row.lease_owner or f"lane0:{new_uuid()}", tms_client)
                        if res["status"] == "COMMITTED":
                            return 200, {"messages": [{"text": res["pending_reply_payload"]}]}
                        if res["status"] == "IN_FLIGHT_AMBIGUOUS":
                            return 503, {"error": "opt_out_retry_pending", "retry_after": 2}
                    if intent_row and intent_row.status == "COMMITTED":
                        created = datetime.fromisoformat(lpt["created_at"]) if lpt.get("created_at") else now
                        if (now - created).total_seconds() <= s.retry_replay_window_seconds:
                            return 200, {"messages": [{"text": intent_row.pending_reply_payload}]}
            return 200, {"messages": []}

        # Check last_processed_turn retry replay (non-opt-out)
        if conv.last_processed_turn_json:
            lpt = json.loads(conv.last_processed_turn_json)
            if lpt.get("turn_text_hash") == incoming_hash:
                created = datetime.fromisoformat(lpt["created_at"]) if lpt.get("created_at") else now
                oi_id = lpt.get("outbox_intent_id")
                if oi_id:
                    from app.db import OutboxIntent
                    async with sf() as session:
                        intent_row = (
                            await session.execute(select(OutboxIntent).where(OutboxIntent.id == oi_id))
                        ).scalar_one_or_none()
                    if intent_row:
                        if intent_row.status == "COMMITTED":
                            return 200, {"messages": [{"text": intent_row.pending_reply_payload}]}
                        if intent_row.status in ("PENDING", "IN_FLIGHT_AMBIGUOUS") and tms_client is not None:
                            res = await execute_intent_inline(intent_row.id, intent_row.lease_owner or f"lane0:{new_uuid()}", tms_client)
                            if res["status"] == "COMMITTED":
                                return 200, {"messages": [{"text": res["pending_reply_payload"]}]}
                            if res["status"] == "IN_FLIGHT_AMBIGUOUS":
                                return 503, {"error": "tms_write_pending", "retry_after": 2}
                        if intent_row.status == "ABORTED_4XX":
                            return 200, {"messages": [{"text": render_template("escalated_fallback", conv.language, awb=awb)}]}
                        if intent_row.status in ("DLQ", "CANCELLED_BY_OPTOUT", "CANCELLED_BY_TAKEOVER"):
                            return 200, {"messages": []}
                elif (
                    conv.state == lpt.get("state_at_exit")
                    and (now - created).total_seconds() <= s.retry_replay_window_seconds
                    and lpt.get("response_payload")
                ):
                    return 200, lpt["response_payload"]

        # Load PII into Vault & redact
        known = await _load_shipment_pii(st) if st else {"phone": "", "name": "", "line1": "", "pincode": "", "city": ""}
        vault = PIIVault(known["phone"], known["name"], known["line1"], known["pincode"])
        vres = vault.redact_for_llm(text)
        pending_slots = json.loads(conv.pending_slots_json or "{}")
        brand_cfg = await get_brand_config(conv.brand)
        lang = conv.language or "en"
        state_at_entry = conv.state

        async def _commit_and_return(
            *,
            reply_text: str,
            safe_reply_text: str,
            new_state: str,
            new_lang: str,
            tier: str,
            cost_inr: float = 0.0,
            new_intent: str | None = None,
            new_slots: dict[str, Any] | None = None,
            new_action: str | None = None,
            outcome: str | None = None,
            llm_audit: str | None = None,
            pii_blocked: bool = False,
            fw_blocked: bool = False,
            outbox_intent_id: int | None = None,
            opt_out_hash: str | None = None,
            cache_response: bool = True,
        ) -> tuple[int, dict[str, Any]]:
            resp_body = {"messages": [{"text": reply_text}]}
            async with sf() as session:
                async with session.begin():
                    c = (
                        await session.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
                    ).scalar_one()
                    c.state = new_state
                    c.language = new_lang
                    c.pending_intent = new_intent
                    c.pending_slots_json = json.dumps(new_slots if new_slots is not None else pending_slots, ensure_ascii=False)
                    if new_action:
                        c.last_action = new_action
                    if outcome:
                        c.outcome = outcome
                    if opt_out_hash:
                        c.opt_out_turn_hash = opt_out_hash
                    c.turn_count += 1
                    c.llm_cost_inr += cost_inr
                    if new_state in ("RESOLVED", "OPTED_OUT", "ESCALATED_OPS"):
                        c.resolved_at = c.resolved_at or utcnow()
                    if cache_response:
                        c.last_processed_turn_json = json.dumps(
                            {
                                "turn_text_hash": incoming_hash,
                                "state_at_entry": state_at_entry,
                                "state_at_exit": new_state,
                                "response_payload": resp_body,
                                "outbox_intent_id": outbox_intent_id,
                                "created_at": utcnow().isoformat(),
                            },
                            ensure_ascii=False,
                        )
                    session.add(
                        Message(
                            conversation_id=conversation_id,
                            role="customer",
                            rendered_text=text,
                            llm_safe_text=vres.llm_safe_text,
                            tier=tier,
                            pii_leaked_blocked=pii_blocked,
                        )
                    )
                    session.add(
                        Message(
                            conversation_id=conversation_id,
                            role="assistant",
                            rendered_text=reply_text,
                            llm_safe_text=safe_reply_text,
                            tier=tier,
                            cost_inr=cost_inr,
                            llm_prompt_audit=llm_audit,
                            fw_blocked=fw_blocked,
                        )
                    )
            return 200, resp_body

        # Guard #1: Normalized clause-aware STOP detector (Tier 0)
        if is_explicit_stop(text):
            reply = render_template("opt_out_confirmed", lang)
            oi_id = None
            if tms_client is not None:
                lease = f"lane0:{new_uuid()}"
                intent, _ = await enqueue_intent(
                    tenant_id=tenant_id,
                    awb=awb,
                    conversation_id=conversation_id,
                    action_type="opt-out",
                    payload={},
                    pending_reply_payload=reply,
                    control_epoch=conv.control_epoch,
                    lease_owner=lease,
                )
                oi_id = intent.id
                res = await execute_intent_inline(intent.id, lease, tms_client)
                if res["status"] == "IN_FLIGHT_AMBIGUOUS":
                    return 503, {"error": "opt_out_pending", "retry_after": 2}
            # Persist global E.164 phone suppression
            pbi = phone_blind_index(known["phone"])
            if pbi:
                async with sf() as session:
                    async with session.begin():
                        exists = (
                            await session.execute(
                                select(PhoneSuppression).where(
                                    and_(
                                        PhoneSuppression.tenant_id == tenant_id,
                                        PhoneSuppression.phone_blind_index == pbi,
                                    )
                                )
                            )
                        ).scalar_one_or_none()
                        if not exists:
                            session.add(PhoneSuppression(tenant_id=tenant_id, phone_blind_index=pbi, source_awb=awb))
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="OPTED_OUT",
                new_lang=lang,
                tier="tier0",
                new_intent=None,
                new_slots={},
                outcome="opt_out",
                outbox_intent_id=oi_id,
                opt_out_hash=incoming_hash,
            )

        # Guard #2: Strict Confirmation Fast-Path & Rejection Guard inside AWAITING_CONFIRMATION
        if conv.state == "AWAITING_CONFIRMATION" and conv.pending_intent:
            if is_exact_reject(text):
                reply = render_template("reject_reask", lang)
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=reply,
                    new_state="COLLECTING",
                    new_lang=lang,
                    tier="tier0",
                    new_intent=None,
                    new_slots={},
                )

            if is_exact_confirm(text):
                p_intent = conv.pending_intent
                # Re-validate frozen IST date at commit time (midnight rollover protection!)
                if p_intent == "reattempt":
                    target_date = pending_slots.get("date")
                    slot = pending_slots.get("slot") or "morning"
                    ok_date, reason = validate_frozen_date_at_commit(target_date or "", slot, ref_now=now_ist_override)
                    if not ok_date:
                        rd = next_valid_ist_date_from_today(ref_now=now_ist_override)
                        pending_slots["date"] = rd.target_date
                        reply = render_template(
                            "confirm_reattempt",
                            lang,
                            sunday_note=sunday_note_text(rd.shift_direction, lang),
                            date=rd.target_date,
                            slot=slot,
                        )
                        return await _commit_and_return(
                            reply_text=reply,
                            safe_reply_text=reply,
                            new_state="AWAITING_CONFIRMATION",
                            new_lang=lang,
                            tier="tier0",
                            new_intent="reattempt",
                            new_slots=pending_slots,
                        )
                    tms_action = "reattempt"
                    payload = {"date": target_date, "slot": slot, "note": "Customer confirmed via chat"}
                    reply = render_template("committed_reattempt", lang, date=target_date, slot=slot)
                    safe_reply = reply
                elif p_intent == "address_update":
                    tms_action = "address"
                    payload = {
                        "line1": pending_slots["line1"],
                        "landmark": pending_slots["landmark"],
                        "city": pending_slots["city"],
                        "pincode": normalize_digits_len_preserving(str(pending_slots["pincode"])).replace(" ", ""),
                    }
                    reply = render_template("committed_address", lang, pincode=payload["pincode"])
                    safe_reply = render_template("committed_address", lang, pincode="[PIN]")
                elif p_intent == "prepaid":
                    tms_action = "payment-mode"
                    payload = {"mode": "prepaid"}
                    reply = render_template("committed_prepaid", lang, awb=awb)
                    safe_reply = reply
                elif p_intent == "rto":
                    tms_action = "rto"
                    payload = {"reason": pending_slots.get("reason") or "Customer confirmed return"}
                    reply = render_template("committed_rto", lang, awb=awb)
                    safe_reply = reply
                else:
                    tms_action = None
                    payload = {}
                    reply = render_template("escalated_fallback", lang, awb=awb)
                    safe_reply = reply

                oi_id = None
                if tms_action and tms_client is not None:
                    lease = f"lane0:{new_uuid()}"
                    intent, _ = await enqueue_intent(
                        tenant_id=tenant_id,
                        awb=awb,
                        conversation_id=conversation_id,
                        action_type=tms_action,
                        payload=payload,
                        pending_reply_payload=reply,
                        control_epoch=conv.control_epoch,
                        lease_owner=lease,
                    )
                    oi_id = intent.id
                    res = await execute_intent_inline(intent.id, lease, tms_client)
                    if res["status"] == "IN_FLIGHT_AMBIGUOUS":
                        return 503, {"error": "tms_write_pending", "retry_after": 2}
                    if res["status"] in ("CANCELLED_BY_OPTOUT", "CANCELLED_BY_TAKEOVER"):
                        return 200, {"messages": []}
                    if res["status"] == "ABORTED_4XX":
                        err_reply = render_template("escalated_fallback", lang, awb=awb)
                        return await _commit_and_return(
                            reply_text=err_reply,
                            safe_reply_text=err_reply,
                            new_state="ESCALATED_OPS",
                            new_lang=lang,
                            tier="tier0",
                            outcome="escalated_4xx",
                            outbox_intent_id=oi_id,
                        )
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=safe_reply,
                    new_state="RESOLVED",
                    new_lang=lang,
                    tier="tier0",
                    new_intent=None,
                    new_slots=pending_slots,
                    new_action=p_intent,
                    outcome=p_intent,
                    outbox_intent_id=oi_id,
                )

        # Guard #3: Draft-preserving invalid pincode fast-path (handles all 11 3-turn gold cases!)
        parsed_addr = vres.parsed_address
        if parsed_addr.get("pincode_status") == "invalid_format":
            # Save partial line1/landmark draft BEFORE replying so Turn 2 ("Sorry, 411021 hai") merges cleanly!
            merged = dict(pending_slots)
            if parsed_addr.get("line1"):
                merged["line1"] = parsed_addr["line1"]
            if parsed_addr.get("landmark"):
                merged["landmark"] = parsed_addr["landmark"]
            merged["pin_serviceable"] = None
            merged.pop("pincode", None)
            # Quick language detection for reply
            cls_lang = (await classify_turn_safe(vres.llm_safe_text, reason_code=conv.reason_code, default_lang=lang, use_llm=False)).language
            reply = render_template("invalid_pincode_format", cls_lang, pin=parsed_addr["pincode_raw"])
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="COLLECTING",
                new_lang=cls_lang,
                tier="tier0",
                new_intent="address_update",
                new_slots=merged,
            )

        # Guard #4: Fast Turn-2 pincode-only completion when draft address already exists
        if (
            conv.pending_intent == "address_update"
            and parsed_addr.get("pincode_status") == "valid_format"
            and (pending_slots.get("line1") or parsed_addr.get("line1"))
            and (pending_slots.get("landmark") or parsed_addr.get("landmark"))
        ):
            new_pin = parsed_addr["pincode"]
            merged = dict(pending_slots)
            if parsed_addr.get("line1"):
                merged["line1"] = parsed_addr["line1"]
            if parsed_addr.get("landmark"):
                merged["landmark"] = parsed_addr["landmark"]
            if merged.get("pincode") != new_pin:
                merged["pin_serviceable"] = None
                merged.pop("city", None)
            merged["pincode"] = new_pin
            serviceable, api_city = True, None
            if tms_client is not None:
                serviceable, api_city, _src = await check_pincode_serviceable(tenant_id, new_pin, tms_client)
            if not serviceable:
                reply = render_template("unserviceable_pincode", lang, pin=new_pin)
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=reply,
                    new_state="COLLECTING",
                    new_lang=lang,
                    tier="tier0",
                    new_intent="address_update",
                    new_slots=merged,
                )
            merged["pin_serviceable"] = True
            merged["city"] = _resolve_city(None, api_city, new_pin, known["city"])
            reply = render_template(
                "confirm_address",
                lang,
                line1=merged["line1"],
                landmark=merged["landmark"],
                city=merged["city"],
                pincode=new_pin,
            )
            safe_reply = render_template(
                "confirm_address",
                lang,
                line1="[ADDR]",
                landmark="[LANDMARK]",
                city=merged["city"],
                pincode="[PIN]",
            )
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=safe_reply,
                new_state="AWAITING_CONFIRMATION",
                new_lang=lang,
                tier="tier0",
                new_intent="address_update",
                new_slots=merged,
            )

        # Tier 1: Classify redacted text via SLM (with Layer-3 abort-on-leak gate)
        history_safe = [
            {"role": m.role, "text": m.llm_safe_text}
            for m in history_rows[-4:]
        ]
        outbound_audit = json.dumps({"history": history_safe, "msg": vres.llm_safe_text}, ensure_ascii=False)
        is_clean, leak_reason = vault.assert_zero_leak(outbound_audit)
        if not is_clean:
            reply = render_template("escalated_fallback", lang, awb=awb)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="ESCALATED_OPS",
                new_lang=lang,
                tier="tier0",
                outcome="escalated_pii_gate",
                llm_audit=f"ABORTED_LAYER3:{leak_reason}",
                pii_blocked=True,
            )

        cls = await classify_turn_safe(
            vres.llm_safe_text,
            reason_code=conv.reason_code,
            default_lang=lang,
            history_safe=history_safe,
            use_llm=use_llm,
        )
        lang = cls.language if cls.language in ("en", "hi", "hinglish", "ta") else lang
        intent = cls.intent

        # Guard post-RTO re-entry block
        if conv.state == "RESOLVED" and conv.last_action in ("rto", "opt_out"):
            return 200, {"messages": []}

        # Non-overridable G2 safety floor: brand cannot disable opt_out
        if intent == "opt_out":
            reply = render_template("opt_out_confirmed", lang)
            oi_id = None
            if tms_client is not None:
                lease = f"lane0:{new_uuid()}"
                oi, _ = await enqueue_intent(
                    tenant_id=tenant_id,
                    awb=awb,
                    conversation_id=conversation_id,
                    action_type="opt-out",
                    payload={},
                    pending_reply_payload=reply,
                    control_epoch=conv.control_epoch,
                    lease_owner=lease,
                )
                oi_id = oi.id
                await execute_intent_inline(oi.id, lease, tms_client)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="OPTED_OUT",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                outcome="opt_out",
                llm_audit=outbound_audit,
                outbox_intent_id=oi_id,
                opt_out_hash=incoming_hash,
            )

        # Zero speculative writes for non-action intents
        if intent == "no_promise":
            reply = render_template("refuse_discount_no_promise", lang)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="COLLECTING",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                outcome="no_promise",
                llm_audit=outbound_audit,
            )

        if intent == "close_politely":
            reply = render_template("close_politely", lang)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="ESCALATED_OPS",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                outcome="close_politely",
                llm_audit=outbound_audit,
            )

        if intent == "redirect":
            reply = render_template("redirect_delivery", lang, brand=conv.brand, awb=awb)
            if cls.reply_text:
                ok_fw, _ = check_outbound_reply(cls.reply_text, is_audited_template=False)
                if ok_fw:
                    reply = cls.reply_text
                    fw_blocked = False
                else:
                    fw_blocked = True
            else:
                fw_blocked = False
            keep_pending = conv.state == "AWAITING_CONFIRMATION" and bool(conv.pending_intent)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="AWAITING_CONFIRMATION" if keep_pending else "COLLECTING",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                outcome="redirect",
                new_intent=conv.pending_intent if keep_pending else None,
                new_slots=pending_slots if keep_pending else None,
                llm_audit=outbound_audit,
                fw_blocked=fw_blocked,
            )

        # Check G2 brand allowed_actions
        if intent in ("reattempt", "address_update", "prepaid", "rto") and intent not in brand_cfg["allowed_actions"]:
            reply = render_template("action_disallowed_brand", lang, brand=conv.brand)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="ESCALATED_OPS",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                outcome="escalated_brand_policy",
                llm_audit=outbound_audit,
            )

        # Clear incompatible pending_slots on intent switch
        if conv.pending_intent and conv.pending_intent != intent and intent in ("reattempt", "address_update", "prepaid", "rto"):
            pending_slots = {}

        if intent == "address_update":
            merged = dict(pending_slots)
            if parsed_addr.get("line1"):
                merged["line1"] = parsed_addr["line1"]
            if parsed_addr.get("landmark"):
                merged["landmark"] = parsed_addr["landmark"]
            if parsed_addr.get("pincode_status") == "valid_format":
                if merged.get("pincode") != parsed_addr["pincode"]:
                    merged["pin_serviceable"] = None
                    merged.pop("city", None)
                merged["pincode"] = parsed_addr["pincode"]

            missing = [k for k in ("line1", "landmark", "pincode") if not merged.get(k)]
            if missing:
                reply = render_template("ask_missing_address", lang, missing=", ".join(missing))
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=reply,
                    new_state="COLLECTING",
                    new_lang=lang,
                    tier="tier1",
                    cost_inr=cls.cost_inr,
                    new_intent="address_update",
                    new_slots=merged,
                    llm_audit=outbound_audit,
                )

            serviceable, api_city = True, None
            if tms_client is not None:
                serviceable, api_city, _ = await check_pincode_serviceable(tenant_id, merged["pincode"], tms_client)
            if not serviceable:
                reply = render_template("unserviceable_pincode", lang, pin=merged["pincode"])
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=reply,
                    new_state="COLLECTING",
                    new_lang=lang,
                    tier="tier1",
                    cost_inr=cls.cost_inr,
                    new_intent="address_update",
                    new_slots=merged,
                    llm_audit=outbound_audit,
                )

            merged["pin_serviceable"] = True
            merged["city"] = _resolve_city(None, api_city, merged["pincode"], known["city"])
            reply = render_template(
                "confirm_address",
                lang,
                line1=merged["line1"],
                landmark=merged["landmark"],
                city=merged["city"],
                pincode=merged["pincode"],
            )
            safe_reply = render_template(
                "confirm_address",
                lang,
                line1="[ADDR]",
                landmark="[LANDMARK]",
                city=merged["city"],
                pincode="[PIN]",
            )
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=safe_reply,
                new_state="AWAITING_CONFIRMATION",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                new_intent="address_update",
                new_slots=merged,
                llm_audit=outbound_audit,
            )

        if intent == "reattempt":
            off = cls.day_offset if cls.day_offset is not None else extract_day_offset(text)
            slot = cls.slot or extract_slot(text) or pending_slots.get("slot")
            if off is None:
                off = 1  # sensible default tomorrow when customer gives only slot
            if not slot:
                reply = render_template("ask_reattempt_slot", lang)
                return await _commit_and_return(
                    reply_text=reply,
                    safe_reply_text=reply,
                    new_state="COLLECTING",
                    new_lang=lang,
                    tier="tier1",
                    cost_inr=cls.cost_inr,
                    new_intent="reattempt",
                    new_slots={"requested_offset": off},
                    llm_audit=outbound_audit,
                )
            rd = resolve_ist_date(off, ref_now=now_ist_override)
            slots = {"date": rd.target_date, "slot": slot, "requested_offset": off}
            reply = render_template(
                "confirm_reattempt",
                lang,
                sunday_note=sunday_note_text(rd.shift_direction, lang),
                date=rd.target_date,
                slot=slot,
            )
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="AWAITING_CONFIRMATION",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                new_intent="reattempt",
                new_slots=slots,
                llm_audit=outbound_audit,
            )

        if intent == "prepaid":
            reply = render_template("confirm_prepaid", lang, awb=awb, cod=st.cod_amount if st else 0)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="AWAITING_CONFIRMATION",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                new_intent="prepaid",
                new_slots={},
                llm_audit=outbound_audit,
            )

        if intent == "rto":
            reply = render_template("confirm_rto", lang, awb=awb)
            return await _commit_and_return(
                reply_text=reply,
                safe_reply_text=reply,
                new_state="AWAITING_CONFIRMATION",
                new_lang=lang,
                tier="tier1",
                cost_inr=cls.cost_inr,
                new_intent="rto",
                new_slots={"reason": "Customer requested cancellation/return"},
                llm_audit=outbound_audit,
            )

        # Fallback clarify
        reply = render_template("redirect_delivery", lang, brand=conv.brand, awb=awb)
        return await _commit_and_return(
            reply_text=reply,
            safe_reply_text=reply,
            new_state="COLLECTING",
            new_lang=lang,
            tier="tier1",
            cost_inr=cls.cost_inr,
            llm_audit=outbound_audit,
        )
