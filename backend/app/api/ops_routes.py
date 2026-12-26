"""Auth-gated Operations Console API: KPIs, Human Takeover/Release, DLQ, Audit Drawer, Brand Config."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import statistics
import time
from datetime import timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import and_, select, update

from app.config import get_settings
from app.db import (
    BrandConfig,
    Conversation,
    Message,
    OutboxIntent,
    ShipmentState,
    TimelineEvent,
    get_session_factory,
    new_uuid,
    utcnow,
)
from app.tenant_service import load_tenant_api_key
from app.tms.client import TMSClient
from app.tms.outbox import enqueue_intent, execute_intent_inline, record_timeline
from app.tms.rate_limiter import get_rate_registry
from app.tms.scheduler import compute_outreach_rate_and_wip

router = APIRouter(prefix="/api/ops", tags=["ops"])

# Lightweight signed session cookies (stateless HMAC token)
def _sign_token(username: str) -> str:
    s = get_settings()
    exp = int(time.time()) + 86400
    payload = f"{username}:{exp}"
    sig = hmac.new(s.session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _verify_token(token: str | None) -> str | None:
    if not token or token.count(":") != 2:
        return None
    username, exp_str, sig = token.split(":")
    try:
        if int(exp_str) < int(time.time()):
            return None
    except ValueError:
        return None
    s = get_settings()
    expected = hmac.new(s.session_secret.encode(), f"{username}:{exp_str}".encode(), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return username
    return None


def require_ops_auth(request: Request) -> str:
    auth_hdr = request.headers.get("Authorization", "")
    token = auth_hdr.removeprefix("Bearer ").strip() if auth_hdr.startswith("Bearer ") else None
    if not token:
        token = request.cookies.get("ops_session")
    user = _verify_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="ops_auth_required")
    return user


class LoginRequest(BaseModel):
    username: str
    password: str


class OpsReplyRequest(BaseModel):
    text: str


class OpsManualActionRequest(BaseModel):
    action_type: str  # reattempt | address | payment-mode | rto | opt-out
    payload: dict[str, Any] = {}


class DLQResolveRequest(BaseModel):
    resolution: str  # ABORTED_MANUAL | COMMITTED_MANUAL


class BrandConfigUpdate(BaseModel):
    tone: str = "warm_concise"
    allowed_actions: list[str] = ["reattempt", "address_update", "prepaid", "rto"]
    languages: list[str] = ["en", "hi", "hinglish", "ta"]


@router.post("/login")
async def ops_login(body: LoginRequest, response: Response):
    s = get_settings()
    ok_user = hmac.compare_digest(body.username, s.ops_demo_user)
    ok_pass = hmac.compare_digest(body.password, s.ops_demo_pass)
    if not (ok_user and ok_pass):
        raise HTTPException(status_code=401, detail="invalid_credentials")
    token = _sign_token(body.username)
    response.set_cookie(
        "ops_session",
        token,
        httponly=True,
        samesite="lax",
        max_age=86400,
    )
    return {"token": token, "username": body.username}


@router.post("/logout")
async def ops_logout(response: Response):
    response.delete_cookie("ops_session")
    return {"ok": True}


@router.get("/metrics")
async def ops_metrics(_user: str = Depends(require_ops_auth)):
    s = get_settings()
    sf = get_session_factory()
    now = utcnow()
    async with sf() as session:
        convs = (await session.execute(select(Conversation))).scalars().all()
        outbox_rows = (await session.execute(select(OutboxIntent))).scalars().all()

    total = len(convs)
    contacted = sum(1 for c in convs if c.turn_count >= 0 and c.outcome != "skipped_non_open")
    resolved_convs = [c for c in convs if c.state in ("RESOLVED", "OPTED_OUT", "ESCALATED_OPS")]
    rescued_convs = [c for c in convs if c.outcome in ("reattempt", "address_update", "prepaid")]
    chat_rescued = sum(1 for c in rescued_convs if not c.voice_called and not c.ops_escalated)
    voice_rescued = sum(1 for c in rescued_convs if c.voice_called)
    ops_rescued = sum(1 for c in rescued_convs if c.ops_escalated)

    ttrs = []
    open_ages = []
    for c in convs:
        ca = c.created_at if c.created_at.tzinfo else c.created_at.replace(tzinfo=timezone.utc)
        if c.resolved_at:
            ra = c.resolved_at if c.resolved_at.tzinfo else c.resolved_at.replace(tzinfo=timezone.utc)
            ttrs.append(max(0.0, (ra - ca).total_seconds()))
        else:
            open_ages.append(max(0.0, (now - ca).total_seconds()))

    median_ttr_s = round(statistics.median(ttrs), 1) if ttrs else 0.0
    open_ages.sort()
    open_p90_s = round(open_ages[int(0.9 * (len(open_ages) - 1))], 1) if open_ages else 0.0

    sum_llm = sum(c.llm_cost_inr for c in convs)
    sum_ch = sum(c.channel_cost_inr for c in convs)
    sum_voice = sum(c.voice_cost_inr for c in convs)
    sum_ops = sum(c.ops_cost_inr for c in convs)
    total_cost = sum_llm + sum_ch + sum_voice + sum_ops
    n_intent = max(1, len(rescued_convs))
    n_deliv = max(0.01, (chat_rescued + voice_rescued + ops_rescued) * s.assumed_p_deliver)

    ambiguous_cnt = sum(1 for o in outbox_rows if o.status == "IN_FLIGHT_AMBIGUOUS")
    dlq_cnt = sum(1 for o in outbox_rows if o.status in ("DLQ", "DLQ_COMPLIANCE_OPTOUT"))
    committed_cnt = sum(1 for o in outbox_rows if o.status == "COMMITTED")

    return {
        "total_conversations": total,
        "contacted": contacted,
        "resolved": len(resolved_convs),
        "rescued_intent": len(rescued_convs),
        "rescued_pct_of_contacted": round((len(rescued_convs) / contacted * 100.0) if contacted else 0.0, 1),
        "rescued_pct_of_resolved": round((len(rescued_convs) / len(resolved_convs) * 100.0) if resolved_convs else 0.0, 1),
        "median_time_to_resolve_s": median_ttr_s,
        "open_age_p90_s": open_p90_s,
        "unit_economics": {
            "llm_cost_inr": round(sum_llm, 2),
            "channel_cost_inr": round(sum_ch, 2),
            "voice_cost_inr": round(sum_voice, 2),
            "ops_cost_inr": round(sum_ops, 2),
            "total_cost_inr": round(total_cost, 2),
            "cost_per_intent_rescue_inr": round(total_cost / n_intent, 2) if rescued_convs else 0.0,
            "cost_per_delivered_rescue_inr": round(total_cost / n_deliv, 2) if rescued_convs else 0.0,
            "assumed_p_deliver": s.assumed_p_deliver,
            "finance_cap_inr": 10.0,
        },
        "outbox": {
            "committed": committed_cnt,
            "in_flight_ambiguous": ambiguous_cnt,
            "dlq": dlq_cnt,
        },
        "rate_limiters": get_rate_registry().all_snapshots(),
        "pacer": compute_outreach_rate_and_wip(),
    }


@router.get("/conversations")
async def list_conversations(
    state: str | None = None,
    reason_code: str | None = None,
    brand: str | None = None,
    language: str | None = None,
    _user: str = Depends(require_ops_auth),
):
    sf = get_session_factory()
    async with sf() as session:
        q = select(Conversation).order_by(Conversation.updated_at.desc()).limit(200)
        if state:
            q = q.where(Conversation.state == state)
        if reason_code:
            q = q.where(Conversation.reason_code == reason_code)
        if brand:
            q = q.where(Conversation.brand == brand)
        if language:
            q = q.where(Conversation.language == language)
        rows = (await session.execute(q)).scalars().all()
        amb_rows = (
            await session.execute(
                select(OutboxIntent.conversation_id).where(OutboxIntent.status == "IN_FLIGHT_AMBIGUOUS")
            )
        ).scalars().all()
        amb_set = set(amb_rows)

    return {
        "items": [
            {
                "id": c.id,
                "awb": c.awb,
                "brand": c.brand,
                "reason_code": c.reason_code,
                "state": c.state,
                "language": c.language,
                "outcome": c.outcome,
                "last_action": c.last_action,
                "control_epoch": c.control_epoch,
                "turn_count": c.turn_count,
                "voice_called": c.voice_called,
                "ops_escalated": c.ops_escalated,
                "is_eval": c.is_eval,
                "has_in_flight_ambiguous": c.id in amb_set,
                "masked_address_summary": c.masked_address_summary,
                "llm_cost_inr": round(c.llm_cost_inr, 4),
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in rows
        ]
    }


@router.get("/conversations/{conversation_id}")
async def get_conversation_detail(conversation_id: str, _user: str = Depends(require_ops_auth)):
    sf = get_session_factory()
    async with sf() as session:
        conv = (
            await session.execute(select(Conversation).where(Conversation.id == conversation_id))
        ).scalar_one_or_none()
        if conv is None:
            raise HTTPException(status_code=404, detail="conversation_not_found")
        msgs = (
            await session.execute(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id.asc())
            )
        ).scalars().all()
        timeline = (
            await session.execute(
                select(TimelineEvent)
                .where(and_(TimelineEvent.tenant_id == conv.tenant_id, TimelineEvent.awb == conv.awb))
                .order_by(TimelineEvent.id.asc())
            )
        ).scalars().all()
        intents = (
            await session.execute(
                select(OutboxIntent)
                .where(and_(OutboxIntent.tenant_id == conv.tenant_id, OutboxIntent.awb == conv.awb))
                .order_by(OutboxIntent.logical_decision_seq.asc())
            )
        ).scalars().all()

    return {
        "conversation": {
            "id": conv.id,
            "awb": conv.awb,
            "brand": conv.brand,
            "reason_code": conv.reason_code,
            "state": conv.state,
            "language": conv.language,
            "outcome": conv.outcome,
            "control_epoch": conv.control_epoch,
            "masked_address_summary": conv.masked_address_summary,
            "has_in_flight_ambiguous": any(i.status == "IN_FLIGHT_AMBIGUOUS" for i in intents),
            "pending_slots": json.loads(conv.pending_slots_json or "{}"),
        },
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "rendered_text": m.rendered_text,
                "llm_safe_text": m.llm_safe_text,
                "tier": m.tier,
                "cost_inr": round(m.cost_inr, 4),
                "llm_prompt_audit": m.llm_prompt_audit,
                "pii_leaked_blocked": m.pii_leaked_blocked,
                "fw_blocked": m.fw_blocked,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
        "timeline": [
            {
                "id": t.id,
                "event_type": t.event_type,
                "detail": json.loads(t.detail_json or "{}"),
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in timeline
        ],
        "outbox_intents": [
            {
                "id": i.id,
                "seq": i.logical_decision_seq,
                "action_type": i.action_type,
                "status": i.status,
                "idempotency_key": i.idempotency_key,
                "attempts": i.attempts,
                "last_error": i.last_error,
            }
            for i in intents
        ],
    }


@router.post("/conversations/{conversation_id}/takeover")
async def ops_takeover(conversation_id: str, user: str = Depends(require_ops_auth)):
    """
    Human Takeover: bumps control_epoch, cancels ONLY PENDING (never-sent) bot intents,
    and returns any IN_FLIGHT_AMBIGUOUS warning banner fencing conflicting manual writes.
    """
    s = get_settings()
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            # Global lock order: shipment_state -> conversation -> outbox_intent
            c_preview = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
            if c_preview is None:
                raise HTTPException(status_code=404, detail="conversation_not_found")
            await session.execute(
                select(ShipmentState)
                .where(and_(ShipmentState.tenant_id == c_preview.tenant_id, ShipmentState.awb == c_preview.awb))
                .with_for_update()
            )
            conv = (
                await session.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
            ).scalar_one()
            conv.state = "HUMAN_ACTIVE"
            conv.control_epoch += 1
            conv.ops_escalated = True
            conv.ops_cost_inr += s.ops_cost_per_takeover_inr
            # Cancel ONLY PENDING (never-sent) intents; leave IN_FLIGHT_AMBIGUOUS surfaced!
            await session.execute(
                update(OutboxIntent)
                .where(
                    and_(
                        OutboxIntent.tenant_id == conv.tenant_id,
                        OutboxIntent.awb == conv.awb,
                        OutboxIntent.action_type != "opt-out",
                        OutboxIntent.status == "PENDING",
                    )
                )
                .values(status="CANCELLED_BY_TAKEOVER", updated_at=utcnow())
            )
            amb = (
                await session.execute(
                    select(OutboxIntent.id).where(
                        and_(
                            OutboxIntent.tenant_id == conv.tenant_id,
                            OutboxIntent.awb == conv.awb,
                            OutboxIntent.status == "IN_FLIGHT_AMBIGUOUS",
                        )
                    )
                )
            ).scalars().all()
            await record_timeline(session, conv.tenant_id, conv.awb, "HUMAN_TAKEOVER", {"ops_user": user, "control_epoch": conv.control_epoch})
            return {"ok": True, "control_epoch": conv.control_epoch, "in_flight_ambiguous_ids": list(amb)}


@router.post("/conversations/{conversation_id}/release")
async def ops_release(conversation_id: str, user: str = Depends(require_ops_auth)):
    """Release conversation back to AI agent, bumping control_epoch on Release as well."""
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            c_preview = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
            if c_preview is None:
                raise HTTPException(status_code=404, detail="conversation_not_found")
            await session.execute(
                select(ShipmentState)
                .where(and_(ShipmentState.tenant_id == c_preview.tenant_id, ShipmentState.awb == c_preview.awb))
                .with_for_update()
            )
            conv = (
                await session.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
            ).scalar_one()
            conv.state = "COLLECTING"
            conv.control_epoch += 1
            await record_timeline(session, conv.tenant_id, conv.awb, "HUMAN_RELEASED", {"ops_user": user, "control_epoch": conv.control_epoch})
            return {"ok": True, "control_epoch": conv.control_epoch}


@router.post("/conversations/{conversation_id}/reply")
async def ops_reply(conversation_id: str, body: OpsReplyRequest, user: str = Depends(require_ops_auth)):
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation_not_found")
            session.add(
                Message(
                    conversation_id=conversation_id,
                    role="ops",
                    rendered_text=body.text,
                    llm_safe_text="[OPS_MESSAGE]",
                    tier="human",
                )
            )
            await record_timeline(session, conv.tenant_id, conv.awb, "OPS_REPLY_SENT", {"ops_user": user})
    return {"ok": True}


@router.post("/conversations/{conversation_id}/manual-action")
async def ops_manual_action(conversation_id: str, body: OpsManualActionRequest, user: str = Depends(require_ops_auth)):
    """Manual Ops TMS write routed through the exact same outbox/opt-out/suppression gate."""
    sf = get_session_factory()
    async with sf() as session:
        conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation_not_found")
    api_key = await load_tenant_api_key(conv.tenant_id)
    if not api_key:
        raise HTTPException(status_code=400, detail="tenant_key_unavailable")
    lease = f"ops:{user}:{new_uuid()}"
    intent, _ = await enqueue_intent(
        tenant_id=conv.tenant_id,
        awb=conv.awb,
        conversation_id=conversation_id,
        action_type=body.action_type,
        payload=body.payload,
        pending_reply_payload=f"Ops applied {body.action_type}",
        control_epoch=conv.control_epoch,
        lease_owner=lease,
    )
    res = await execute_intent_inline(intent.id, lease, TMSClient(conv.tenant_id, api_key))
    return res


@router.post("/dlq/{intent_id}/resolve")
async def ops_resolve_dlq(intent_id: int, body: DLQResolveRequest, user: str = Depends(require_ops_auth)):
    if body.resolution not in ("ABORTED_MANUAL", "COMMITTED_MANUAL"):
        raise HTTPException(status_code=400, detail="invalid_resolution")
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            row = (await session.execute(select(OutboxIntent).where(OutboxIntent.id == intent_id).with_for_update())).scalar_one_or_none()
            if row is None:
                raise HTTPException(status_code=404, detail="intent_not_found")
            row.status = body.resolution
            await record_timeline(session, row.tenant_id, row.awb, "DLQ_RESOLVED_MANUAL", {"intent_id": intent_id, "resolution": body.resolution, "ops_user": user})
    return {"ok": True, "status": body.resolution}


@router.get("/brands")
async def list_brands(_user: str = Depends(require_ops_auth)):
    sf = get_session_factory()
    async with sf() as session:
        rows = (await session.execute(select(BrandConfig).order_by(BrandConfig.brand.asc()))).scalars().all()
    return {
        "brands": [
            {
                "brand": b.brand,
                "tone": b.tone,
                "allowed_actions": json.loads(b.allowed_actions_json),
                "languages": json.loads(b.languages_json),
                "non_overridable_safety_floor": ["opt_out", "pii_vault", "tier2_no_promise_firewall"],
            }
            for b in rows
        ]
    }


@router.put("/brands/{brand}")
async def upsert_brand(brand: str, body: BrandConfigUpdate, _user: str = Depends(require_ops_auth)):
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            row = (await session.execute(select(BrandConfig).where(BrandConfig.brand == brand))).scalar_one_or_none()
            if row:
                row.tone = body.tone
                row.allowed_actions_json = json.dumps(body.allowed_actions)
                row.languages_json = json.dumps(body.languages)
            else:
                session.add(
                    BrandConfig(
                        brand=brand,
                        tone=body.tone,
                        allowed_actions_json=json.dumps(body.allowed_actions),
                        languages_json=json.dumps(body.languages),
                    )
                )
    return {"ok": True, "brand": brand}


@router.get("/eval-report")
async def get_eval_report(_user: str = Depends(require_ops_auth)):
    p = Path("eval/results.json")
    if not p.exists():
        return {"available": False}
    return {"available": True, "results": json.loads(p.read_text(encoding="utf-8"))}
