"""Exact automated-grader Test Hooks (gated behind ENABLE_EVAL_HOOKS=true, fail-closed 404)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent.orchestrator import process_customer_message, start_conversation
from app.config import get_settings
from app.db import Conversation, get_session_factory
from app.tenant_service import load_tenant_api_key, resolve_or_create_tenant
from app.tms.client import TMSClient

router = APIRouter(prefix="/api/eval", tags=["eval"])

# Simple single-process sliding-window IP rate limiter (generous default >=120/min for single-NAT grader)
_ip_hits: dict[str, deque[float]] = defaultdict(deque)


def _check_eval_enabled_and_limit(request: Request) -> None:
    s = get_settings()
    if not s.enable_eval_hooks:
        raise HTTPException(status_code=404, detail="Not Found")
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    q = _ip_hits[ip]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= s.eval_rate_limit_per_ip:
        raise HTTPException(status_code=429, detail="eval_rate_limit_exceeded")
    q.append(now)


class StartEvalRequest(BaseModel):
    awb: str = Field(..., min_length=1, max_length=128)
    tms_api_key: str = Field(..., min_length=1, max_length=256)


class EvalMessageRequest(BaseModel):
    text: str = Field(..., min_length=0, max_length=2000)


@router.post("/conversations")
async def eval_start_conversation(body: StartEvalRequest, request: Request):
    _check_eval_enabled_and_limit(request)
    tenant_id = await resolve_or_create_tenant(body.tms_api_key, is_owned=False, label="eval-tenant")
    client = TMSClient(tenant_id=tenant_id, api_key=body.tms_api_key)

    # Prefer GET /v1/ndr?awb={awb}&status=open (authoritative for reason_code/customer/preferred_language)
    ndr_resp = await client.get_ndr_by_awb(body.awb, status="open", lane=0)
    ndr_event = None
    if ndr_resp.ok and isinstance(ndr_resp.data, dict):
        items = ndr_resp.data.get("data") or []
        if items:
            # Select latest attempt_no / attempted_at
            items.sort(key=lambda x: (int(x.get("attempt_no") or 1), str(x.get("attempted_at") or "")), reverse=True)
            ndr_event = dict(items[0])
            ndr_event["status"] = "open"

    if ndr_event is None:
        # Fallback to GET /v1/shipments/{awb} to distinguish 404 vs delivered/rto
        ship_resp = await client.get_shipment(body.awb, lane=0)
        if not ship_resp.ok or not isinstance(ship_resp.data, dict):
            code = 404 if ship_resp.status_code == 404 else (ship_resp.status_code or 502)
            raise HTTPException(status_code=code, detail="shipment_or_ndr_not_found")
        sh = ship_resp.data
        ndr_event = {
            "ndr_id": None,
            "awb": body.awb,
            "brand": sh.get("brand") or "Default",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "attempt_no": 1,
            "payment_mode": sh.get("payment_mode") or "COD",
            "cod_amount": sh.get("cod_amount") or 0,
            "status": str(sh.get("status") or "closed").lower(),
            "address": sh.get("address") or {},
            "customer": {},
        }

    cid, messages = await start_conversation(
        tenant_id=tenant_id,
        awb=body.awb,
        ndr_event=ndr_event,
        is_eval=True,
    )
    return {"conversation_id": cid, "messages": messages}


@router.post("/conversations/{conversation_id}/messages")
async def eval_send_message(conversation_id: str, body: EvalMessageRequest, request: Request):
    _check_eval_enabled_and_limit(request)
    sf = get_session_factory()
    async with sf() as session:
        conv = (
            await session.execute(select(Conversation).where(Conversation.id == conversation_id))
        ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation_not_found")

    s = get_settings()
    if conv.turn_count >= s.eval_max_turns_per_conv:
        raise HTTPException(status_code=429, detail="max_turns_exceeded")

    api_key = await load_tenant_api_key(conv.tenant_id)
    tms_client = TMSClient(tenant_id=conv.tenant_id, api_key=api_key) if api_key else None
    status_code, resp_body = await process_customer_message(
        conversation_id,
        body.text,
        tms_client,
        use_llm=True,
    )
    return JSONResponse(status_code=status_code, content=resp_body)
