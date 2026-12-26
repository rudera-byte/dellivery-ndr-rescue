"""Integration tests for Engine A (outbox idempotency, opt-out absorbing gate, eval hooks)."""
from __future__ import annotations

import json
import os
import tempfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.orchestrator import process_customer_message, start_conversation
from app.config import get_settings
from app.db import init_db, reset_db_engine
from app.tms.client import TMSClient
from app.tms.outbox import enqueue_intent, execute_intent_inline


@pytest.mark.asyncio
async def test_idempotency_under_lost_response_and_optout_bypass(tmp_path):
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp_path}/test.db"
    os.environ["ENABLE_EVAL_HOOKS"] = "true"
    get_settings.cache_clear()
    await reset_db_engine()
    await init_db()

    seen_keys: list[str] = []
    calls = {"reattempt": 0, "optout": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers.get("Idempotency-Key", "")
        if request.url.path.endswith("/reattempt"):
            calls["reattempt"] += 1
            seen_keys.append(key)
            if calls["reattempt"] == 1:
                return httpx.Response(500, json={"error": "simulated_lost_response_after_commit"})
            return httpx.Response(200, json={"ok": True})
        if request.url.path.endswith("/opt-out"):
            calls["optout"] += 1
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"pincode": "560038", "valid": True, "serviceable": True})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        tms = TMSClient("t-test", "tms_fake", base_url="https://mock.tms", http_client=http_client)
        intent, deduped = await enqueue_intent(
            tenant_id="t-test",
            awb="AWB1",
            conversation_id=None,
            action_type="reattempt",
            payload={"date": "2026-12-28", "slot": "morning", "note": "n1"},
            pending_reply_payload="Scheduled!",
            control_epoch=1,
            lease_owner="lane0:r1",
        )
        assert not deduped
        res = await execute_intent_inline(intent.id, "lane0:r1", tms, deadline_ms=5000)
        assert res["status"] == "COMMITTED"
        assert calls["reattempt"] == 2
        # Both retry attempts MUST reuse the EXACT same Idempotency-Key
        assert seen_keys[0] == seen_keys[1]

        # Duplicate with different volatile `note` MUST dedupe
        intent_dup, deduped2 = await enqueue_intent(
            tenant_id="t-test",
            awb="AWB1",
            conversation_id=None,
            action_type="reattempt",
            payload={"date": "2026-12-28", "slot": "morning", "note": "different-note"},
            pending_reply_payload="Scheduled!",
            control_epoch=1,
            lease_owner="lane0:r2",
        )
        assert deduped2 and intent_dup.id == intent.id

        # Opt-out cancels any pending non-opt-out intent and commits
        intent_pending, _ = await enqueue_intent(
            tenant_id="t-test",
            awb="AWB1",
            conversation_id=None,
            action_type="reattempt",
            payload={"date": "2026-12-29", "slot": "evening"},
            pending_reply_payload="Scheduled eve!",
            control_epoch=1,
            lease_owner="lane0:r3",
        )
        opt_intent, _ = await enqueue_intent(
            tenant_id="t-test",
            awb="AWB1",
            conversation_id=None,
            action_type="opt-out",
            payload={},
            pending_reply_payload="Opted out",
            control_epoch=1,
            lease_owner="lane0:r4",
        )
        res_opt = await execute_intent_inline(opt_intent.id, "lane0:r4", tms, deadline_ms=5000)
        assert res_opt["status"] == "COMMITTED"
        assert calls["optout"] == 1
        # Pending reattempt must now be CANCELLED_BY_OPTOUT
        res_stale = await execute_intent_inline(intent_pending.id, "lane0:r3", tms, deadline_ms=2000)
        assert res_stale["status"] == "CANCELLED_BY_OPTOUT"


def test_eval_hooks_disabled_returns_404(tmp_path):
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp_path}/test_off.db"
    os.environ["ENABLE_EVAL_HOOKS"] = "false"
    get_settings.cache_clear()
    from app.main import app

    with TestClient(app) as client:
        r = client.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "tms_abc"})
        assert r.status_code == 404
