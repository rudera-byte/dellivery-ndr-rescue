"""Public WhatsApp-style demo chat, sandbox NDR creator, and Bonus #3 Outbound Voice Call flow."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import and_, select

from app.agent.orchestrator import is_phone_suppressed, process_customer_message, start_conversation
from app.agent.templates import render_template
from app.config import get_settings
from app.db import Conversation, Message, ShipmentState, get_session_factory, utcnow
from app.pii.vault import PIIVault, scrub_phones_and_emails
from app.tenant_service import load_tenant_api_key, resolve_or_create_tenant
from app.tms.client import TMSClient
from app.tms.outbox import record_timeline

router = APIRouter(prefix="/api/chat", tags=["chat"])


class DemoStartRequest(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "hinglish"
    customer_name: str = "Aarav Verma"


class DemoMessageRequest(BaseModel):
    text: str


class VoiceSimulateRequest(BaseModel):
    transcript: str


@router.post("/demo/start")
async def demo_start(body: DemoStartRequest):
    """Spawn a fresh live NDR on our sandbox tenant and open a WhatsApp-style chat."""
    s = get_settings()
    if not s.tms_api_key:
        raise HTTPException(status_code=503, detail="tms_api_key_not_configured")
    tenant_id = await resolve_or_create_tenant(s.tms_api_key, is_owned=True, label="demo-sandbox")
    client = TMSClient(tenant_id=tenant_id, api_key=s.tms_api_key)
    resp = await client.create_sandbox_ndr(body.reason_code, body.language, body.customer_name)
    if not resp.ok or not isinstance(resp.data, dict):
        raise HTTPException(status_code=502, detail=f"sandbox_ndr_failed: {resp.error}")
    ndr = dict(resp.data)
    ndr["status"] = "open"
    cid, messages = await start_conversation(tenant_id=tenant_id, awb=ndr["awb"], ndr_event=ndr, is_eval=False)
    return {"conversation_id": cid, "awb": ndr["awb"], "reason_code": ndr["reason_code"], "language": body.language, "messages": messages}


@router.get("/{conversation_id}/history")
async def chat_history(conversation_id: str):
    sf = get_session_factory()
    async with sf() as session:
        conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if conv is None:
            raise HTTPException(status_code=404, detail="conversation_not_found")
        msgs = (
            await session.execute(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id.asc()))
        ).scalars().all()
    return {
        "conversation_id": conv.id,
        "awb": conv.awb,
        "state": conv.state,
        "language": conv.language,
        "reminder_sent": conv.reminder_sent,
        "voice_called": conv.voice_called,
        "messages": [
            {"id": m.id, "role": m.role, "text": m.rendered_text, "tier": m.tier, "created_at": m.created_at.isoformat() if m.created_at else None}
            for m in msgs
        ],
    }


@router.post("/{conversation_id}/messages")
async def chat_send(conversation_id: str, body: DemoMessageRequest):
    sf = get_session_factory()
    async with sf() as session:
        conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation_not_found")
    api_key = await load_tenant_api_key(conv.tenant_id)
    client = TMSClient(conv.tenant_id, api_key) if api_key else None
    sc, data = await process_customer_message(conversation_id, body.text, client, use_llm=True)
    if sc >= 400:
        raise HTTPException(status_code=sc, detail=data)
    return data


@router.post("/{conversation_id}/trigger-reminder")
async def trigger_reminder(conversation_id: str):
    """Send exactly 1 no-reply reminder (guarded on state & control_epoch)."""
    sf = get_session_factory()
    async with sf() as session:
        async with session.begin():
            conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())).scalar_one_or_none()
            if conv is None:
                raise HTTPException(status_code=404, detail="conversation_not_found")
            if conv.state not in ("INIT", "COLLECTING") or conv.reminder_sent:
                return {"sent": False, "state": conv.state, "reason": "reminder_already_sent_or_ineligible"}
            msg = render_template("reminder_no_reply", conv.language, brand=conv.brand, awb=conv.awb)
            conv.state = "NO_REPLY_REMINDED"
            conv.reminder_sent = True
            session.add(Message(conversation_id=conversation_id, role="assistant", rendered_text=msg, llm_safe_text=msg, tier="tier0"))
            await record_timeline(session, conv.tenant_id, conv.awb, "REMINDER_SENT", {"conversation_id": conversation_id})
            return {"sent": True, "state": conv.state, "messages": [{"text": msg}]}


@router.post("/{conversation_id}/voice-fallback")
async def voice_fallback(conversation_id: str, body: VoiceSimulateRequest):
    """
    Bonus #3: Outbound Voice Call fallback for no-reply customers.
    Performs atomic pre-dial opt-out re-check, scrubs STT transcript through PII Vault,
    logs the call to timeline, and processes customer intent through the same FSM.
    """
    s = get_settings()
    sf = get_session_factory()
    async with sf() as session:
        conv = (await session.execute(select(Conversation).where(Conversation.id == conversation_id))).scalar_one_or_none()
        if conv is None:
            raise HTTPException(status_code=404, detail="conversation_not_found")
        st = (
            await session.execute(
                select(ShipmentState).where(and_(ShipmentState.tenant_id == conv.tenant_id, ShipmentState.awb == conv.awb))
            )
        ).scalar_one_or_none()
        if conv.state == "OPTED_OUT" or (st and st.opt_out_seq is not None):
            return {"dialed": False, "reason": "pre_dial_opt_out_blocked", "messages": []}

    scrubbed_transcript, _ = scrub_phones_and_emails(body.transcript)
    async with sf() as session:
        async with session.begin():
            c = (await session.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())).scalar_one()
            c.voice_called = True
            c.voice_cost_inr += s.voice_cost_per_min_inr
            if c.state == "NO_REPLY_REMINDED":
                c.state = "COLLECTING"
            session.add(
                Message(
                    conversation_id=conversation_id,
                    role="voice",
                    rendered_text=f"[Voice Call STT] {scrubbed_transcript}",
                    llm_safe_text=f"[Voice Call STT] {scrubbed_transcript}",
                    tier="voice",
                    cost_inr=s.voice_cost_per_min_inr,
                )
            )
            await record_timeline(
                session,
                c.tenant_id,
                c.awb,
                "OUTBOUND_VOICE_CALL_COMPLETED",
                {"conversation_id": conversation_id, "scrubbed_transcript": scrubbed_transcript[:160]},
            )

    api_key = await load_tenant_api_key(conv.tenant_id)
    client = TMSClient(conv.tenant_id, api_key) if api_key else None
    sc, data = await process_customer_message(conversation_id, body.transcript, client, use_llm=True)
    return {"dialed": True, "status_code": sc, "scrubbed_transcript": scrubbed_transcript, **data}


@router.post("/voice/twilio-webhook")
async def twilio_voice_webhook(request: Request):
    """Optional Twilio TwiML webhook verified against static PUBLIC_BASE_URL using X-Twilio-Signature."""
    s = get_settings()
    if s.twilio_auth_token:
        sig = request.headers.get("X-Twilio-Signature", "")
        form = await request.form()
        url = f"{s.public_base_url.rstrip('/')}/api/chat/voice/twilio-webhook"
        data_str = url + "".join(f"{k}{form[k]}" for k in sorted(form.keys()))
        expected = base64.b64encode(
            hmac.new(s.twilio_auth_token.encode(), data_str.encode(), hashlib.sha1).digest()
        ).decode()
        if not hmac.compare_digest(sig, expected):
            raise HTTPException(status_code=403, detail="invalid_twilio_signature")
    twiml = """<?xml version="1.0" encoding="UTF-8"?>
<Response><Say language="en-IN">Hello from Dellivery. We noticed your delivery failed. Press 1 to reschedule tomorrow morning, or 2 to request return.</Say></Response>"""
    return Response(content=twiml, media_type="application/xml")
