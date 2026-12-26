"""Write-ahead idempotent outbox with 3-table lock order, leases, opt-out bypass, and fenced DLQ."""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import (
    Conversation,
    OutboxIntent,
    ShipmentState,
    TimelineEvent,
    get_session_factory,
    new_uuid,
    utcnow,
)
from app.tms.client import TMSClient, TMSResponse


ACTIVE_DEDUPE_STATUSES = ("PENDING", "IN_FLIGHT_AMBIGUOUS", "COMMITTED")
TERMINAL_FENCE_CLEAR = ("COMMITTED", "ABORTED_4XX", "CANCELLED_BY_OPTOUT", "CANCELLED_BY_TAKEOVER", "ABORTED_MANUAL", "COMMITTED_MANUAL")


def canonical_payload_hash(endpoint: str, payload: dict[str, Any]) -> str:
    """Hash endpoint + core fields excluding volatile metadata (note, timestamps)."""
    core = {k: v for k, v in payload.items() if k not in ("note", "timestamp", "created_at", "turn_id")}
    canonical = json.dumps({"endpoint": endpoint, "core": core}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def action_endpoint(awb: str, action_type: str) -> str:
    mapping = {
        "reattempt": f"/v1/shipments/{awb}/reattempt",
        "address": f"/v1/shipments/{awb}/address",
        "payment-mode": f"/v1/shipments/{awb}/payment-mode",
        "rto": f"/v1/shipments/{awb}/rto",
        "opt-out": f"/v1/shipments/{awb}/opt-out",
    }
    return mapping[action_type]


async def record_timeline(
    session: AsyncSession, tenant_id: str, awb: str, event_type: str, detail: dict[str, Any]
) -> None:
    session.add(
        TimelineEvent(
            tenant_id=tenant_id,
            awb=awb,
            event_type=event_type,
            detail_json=json.dumps(detail, ensure_ascii=False),
        )
    )


async def enqueue_intent(
    *,
    tenant_id: str,
    awb: str,
    conversation_id: str | None,
    action_type: str,
    payload: dict[str, Any],
    pending_reply_payload: str,
    control_epoch: int,
    lease_owner: str,
    lease_seconds: float = 25.0,
) -> tuple[OutboxIntent, bool]:
    """
    Short DB transaction enforcing 3-table lock order: shipment_state -> conversation -> outbox_intent.
    Returns (intent, is_deduped_existing). Releases DB locks immediately before any HTTP call.
    """
    endpoint = action_endpoint(awb, action_type)
    p_hash = canonical_payload_hash(endpoint, payload)
    sf = get_session_factory()

    async with sf() as session:
        async with session.begin():
            # 1) Lock/create shipment_state first
            st_q = select(ShipmentState).where(
                and_(ShipmentState.tenant_id == tenant_id, ShipmentState.awb == awb)
            )
            st = (await session.execute(st_q.with_for_update())).scalar_one_or_none()
            if st is None:
                st = ShipmentState(tenant_id=tenant_id, awb=awb)
                session.add(st)
                await session.flush()

            # 2) Lock conversation if present
            if conversation_id:
                await session.execute(
                    select(Conversation).where(Conversation.id == conversation_id).with_for_update()
                )

            # 3) Check absorbing opt-out gate for non-opt-out intents
            if action_type != "opt-out" and st.opt_out_seq is not None:
                existing_opt = (
                    await session.execute(
                        select(OutboxIntent).where(
                            and_(
                                OutboxIntent.tenant_id == tenant_id,
                                OutboxIntent.awb == awb,
                                OutboxIntent.action_type == "opt-out",
                            )
                        )
                    )
                ).scalars().first()
                if existing_opt:
                    return existing_opt, True

            # 4) Payload-hash dedupe (ignores ABORTED_4XX and volatile note)
            dup = (
                await session.execute(
                    select(OutboxIntent)
                    .where(
                        and_(
                            OutboxIntent.tenant_id == tenant_id,
                            OutboxIntent.awb == awb,
                            OutboxIntent.payload_hash == p_hash,
                            OutboxIntent.status.in_(ACTIVE_DEDUPE_STATUSES),
                        )
                    )
                    .order_by(OutboxIntent.logical_decision_seq.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if dup is not None:
                return dup, True

            # 5) Allocate monotonic sequence & insert leased intent
            st.current_seq += 1
            seq = st.current_seq
            if action_type == "opt-out":
                st.opt_out_seq = seq
                # Absorbing opt-out: cancel ALL prior non-opt-out PENDING & IN_FLIGHT_AMBIGUOUS intents
                await session.execute(
                    update(OutboxIntent)
                    .where(
                        and_(
                            OutboxIntent.tenant_id == tenant_id,
                            OutboxIntent.awb == awb,
                            OutboxIntent.action_type != "opt-out",
                            OutboxIntent.status.in_(("PENDING", "IN_FLIGHT_AMBIGUOUS")),
                        )
                    )
                    .values(status="CANCELLED_BY_OPTOUT", updated_at=utcnow())
                )

            intent = OutboxIntent(
                tenant_id=tenant_id,
                awb=awb,
                conversation_id=conversation_id,
                logical_decision_seq=seq,
                idempotency_key=new_uuid(),
                action_type=action_type,
                endpoint=endpoint,
                payload_json=json.dumps(payload, ensure_ascii=False),
                payload_hash=p_hash,
                pending_reply_payload=pending_reply_payload,
                control_epoch=control_epoch,
                status="PENDING",
                lease_owner=lease_owner,
                lease_until=utcnow() + timedelta(seconds=lease_seconds),
            )
            session.add(intent)
            await session.flush()
            await record_timeline(
                session,
                tenant_id,
                awb,
                f"OUTBOX_ENQUEUED_{action_type.upper()}",
                {"seq": seq, "idempotency_key": intent.idempotency_key},
            )
            return intent, False


async def _authoritative_intent_state(intent_id: int) -> dict[str, Any]:
    sf = get_session_factory()
    async with sf() as session:
        row = (
            await session.execute(select(OutboxIntent).where(OutboxIntent.id == intent_id))
        ).scalar_one_or_none()
        if not row:
            return {"status": "MISSING", "pending_reply_payload": "", "last_error": "missing"}
        return {
            "status": row.status,
            "pending_reply_payload": row.pending_reply_payload,
            "last_error": row.last_error,
            "idempotency_key": row.idempotency_key,
        }


async def execute_intent_inline(
    intent_id: int,
    lease_owner: str,
    tms_client: TMSClient,
    *,
    deadline_ms: int | None = None,
) -> dict[str, Any]:
    """
    Synchronously execute an outbox_intent inside Lane 0 with bounded inline retries,
    wire-time opt_out_seq & control_epoch checks, and authoritative re-SELECT after 0-row CAS.
    """
    s = get_settings()
    budget_ms = deadline_ms if deadline_ms is not None else s.inline_deadline_ms
    deadline_mono = time.monotonic() + (budget_ms / 1000.0)
    sf = get_session_factory()

    async with sf() as session:
        intent = (await session.execute(select(OutboxIntent).where(OutboxIntent.id == intent_id))).scalar_one()
        action_type = intent.action_type
        tenant_id = intent.tenant_id
        awb = intent.awb
        conv_id = intent.conversation_id
        endpoint = intent.endpoint
        payload = json.loads(intent.payload_json)
        idem_key = intent.idempotency_key
        expected_epoch = intent.control_epoch
        pending_reply = intent.pending_reply_payload

    async def pre_send_guard() -> tuple[bool, str]:
        async with sf() as sess:
            st = (
                await sess.execute(
                    select(ShipmentState).where(
                        and_(ShipmentState.tenant_id == tenant_id, ShipmentState.awb == awb)
                    )
                )
            ).scalar_one_or_none()
            if action_type != "opt-out" and st and st.opt_out_seq is not None:
                return False, "cancelled_by_optout"
            if conv_id and action_type != "opt-out":
                conv = (
                    await sess.execute(select(Conversation).where(Conversation.id == conv_id))
                ).scalar_one_or_none()
                if conv and conv.control_epoch != expected_epoch:
                    return False, "cancelled_by_takeover"
        return True, ""

    attempt = 0
    last_resp: TMSResponse | None = None
    while time.monotonic() < deadline_mono:
        attempt += 1
        # Mark IN_FLIGHT_AMBIGUOUS prior to wire send (monotonic CAS)
        async with sf() as session:
            async with session.begin():
                res = await session.execute(
                    update(OutboxIntent)
                    .where(
                        and_(
                            OutboxIntent.id == intent_id,
                            OutboxIntent.lease_owner == lease_owner,
                            OutboxIntent.status.in_(("PENDING", "IN_FLIGHT_AMBIGUOUS")),
                        )
                    )
                    .values(status="IN_FLIGHT_AMBIGUOUS", attempts=attempt, updated_at=utcnow())
                )
                if res.rowcount == 0:
                    return await _authoritative_intent_state(intent_id)

        resp = await tms_client.post_action(
            endpoint,
            payload,
            idem_key,
            lane=0,
            deadline_mono=deadline_mono,
            pre_send_guard=pre_send_guard,
        )
        last_resp = resp

        if resp.error in ("cancelled_by_optout", "cancelled_by_takeover"):
            new_status = "CANCELLED_BY_OPTOUT" if resp.error == "cancelled_by_optout" else "CANCELLED_BY_TAKEOVER"
            async with sf() as session:
                async with session.begin():
                    await session.execute(
                        update(OutboxIntent)
                        .where(and_(OutboxIntent.id == intent_id, OutboxIntent.status.in_(("PENDING", "IN_FLIGHT_AMBIGUOUS"))))
                        .values(status=new_status, updated_at=utcnow())
                    )
            return await _authoritative_intent_state(intent_id)

        if resp.ok:
            async with sf() as session:
                async with session.begin():
                    res = await session.execute(
                        update(OutboxIntent)
                        .where(
                            and_(
                                OutboxIntent.id == intent_id,
                                OutboxIntent.lease_owner == lease_owner,
                                OutboxIntent.status.in_(("PENDING", "IN_FLIGHT_AMBIGUOUS")),
                            )
                        )
                        .values(status="COMMITTED", updated_at=utcnow(), last_error=None)
                    )
                    if res.rowcount == 0:
                        return await _authoritative_intent_state(intent_id)
                    st = (
                        await session.execute(
                            select(ShipmentState).where(
                                and_(ShipmentState.tenant_id == tenant_id, ShipmentState.awb == awb)
                            )
                        )
                    ).scalar_one_or_none()
                    if st:
                        st.last_payload_hash = canonical_payload_hash(endpoint, payload)
                        st.last_committed_at = utcnow()
                        if action_type == "rto":
                            st.status = "rto"
                        elif action_type == "payment-mode":
                            st.payment_mode = "PREPAID"
                        elif action_type == "opt-out":
                            st.status = "opted_out"
                    await record_timeline(
                        session,
                        tenant_id,
                        awb,
                        f"TMS_WRITE_COMMITTED_{action_type.upper()}",
                        {"idempotency_key": idem_key, "attempts": attempt, "payload": payload},
                    )
            return {
                "status": "COMMITTED",
                "pending_reply_payload": pending_reply,
                "idempotency_key": idem_key,
                "attempts": attempt,
                "tms_data": resp.data,
            }

        # Non-retryable 4xx (except 429)
        if resp.status_code is not None and 400 <= resp.status_code < 500 and resp.status_code != 429:
            async with sf() as session:
                async with session.begin():
                    res = await session.execute(
                        update(OutboxIntent)
                        .where(
                            and_(
                                OutboxIntent.id == intent_id,
                                OutboxIntent.lease_owner == lease_owner,
                                OutboxIntent.status.in_(("PENDING", "IN_FLIGHT_AMBIGUOUS")),
                            )
                        )
                        .values(status="ABORTED_4XX", last_error=resp.error, updated_at=utcnow())
                    )
                    if res.rowcount == 0:
                        return await _authoritative_intent_state(intent_id)
                    await record_timeline(
                        session,
                        tenant_id,
                        awb,
                        f"TMS_WRITE_REJECTED_{resp.status_code}",
                        {"idempotency_key": idem_key, "error": resp.error},
                    )
            return {
                "status": "ABORTED_4XX",
                "pending_reply_payload": pending_reply,
                "idempotency_key": idem_key,
                "status_code": resp.status_code,
                "last_error": resp.error,
            }

        # Retryable 5xx / timeout / 429: bounded jittered backoff inside remaining deadline
        rem = deadline_mono - time.monotonic()
        if rem <= 0.2:
            break
        backoff = resp.retry_after if resp.status_code == 429 and resp.retry_after > 0 else min(2.0, 0.35 * (2 ** min(attempt, 3)))
        backoff = min(rem - 0.1, backoff + random.uniform(0.0, 0.25))
        if backoff > 0:
            await asyncio.sleep(backoff)

    # Inline budget exhausted -> leave IN_FLIGHT_AMBIGUOUS with expired lease for Lane 1
    async with sf() as session:
        async with session.begin():
            await session.execute(
                update(OutboxIntent)
                .where(and_(OutboxIntent.id == intent_id, OutboxIntent.lease_owner == lease_owner))
                .values(
                    lease_until=utcnow(),
                    last_error=(last_resp.error if last_resp else "inline_deadline_exhausted"),
                    updated_at=utcnow(),
                )
            )
    return {
        "status": "IN_FLIGHT_AMBIGUOUS",
        "pending_reply_payload": pending_reply,
        "idempotency_key": idem_key,
        "last_error": last_resp.error if last_resp else "inline_deadline_exhausted",
    }
