"""Owned-tenant webhook receiver with HMAC/secret verification + mandatory TMS re-fetch."""
from __future__ import annotations

import hashlib
import hmac

from fastapi import APIRouter, HTTPException, Request

from app.config import get_settings
from app.tenant_service import load_tenant_api_key
from app.tms.client import TMSClient
from app.agent.orchestrator import start_conversation
from sqlalchemy import select
from app.db import TenantSecret, get_session_factory

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/tms/{secret}")
async def receive_tms_webhook(secret: str, request: Request):
    s = get_settings()
    if not hmac.compare_digest(secret, s.webhook_secret):
        raise HTTPException(status_code=403, detail="invalid_webhook_secret")
    body = await request.json()
    awb = body.get("awb")
    if not awb:
        return {"ok": True, "ignored": "missing_awb"}

    # Only accept webhooks for configured owned tenant (never eval tenants)
    sf = get_session_factory()
    async with sf() as session:
        owned = (
            await session.execute(select(TenantSecret).where(TenantSecret.is_owned.is_(True)).limit(1))
        ).scalar_one_or_none()
    if not owned:
        return {"ok": True, "ignored": "no_owned_tenant"}
    api_key = await load_tenant_api_key(owned.tenant_id)
    if not api_key:
        return {"ok": True, "ignored": "no_key"}

    # Mandatory TMS re-fetch before trusting webhook payload
    client = TMSClient(owned.tenant_id, api_key)
    resp = await client.get_ndr_by_awb(awb, status="open", lane=0)
    if not resp.ok or not isinstance(resp.data, dict) or not resp.data.get("data"):
        return {"ok": True, "ignored": "not_open_on_tms"}
    items = sorted(
        resp.data["data"],
        key=lambda x: (int(x.get("attempt_no") or 1), str(x.get("attempted_at") or "")),
        reverse=True,
    )
    ndr = dict(items[0])
    ndr["status"] = "open"
    cid, _ = await start_conversation(tenant_id=owned.tenant_id, awb=awb, ndr_event=ndr, is_eval=False)
    return {"ok": True, "conversation_id": cid}
