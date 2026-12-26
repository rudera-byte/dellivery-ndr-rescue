# Dellivery NDR Rescue

AI-powered multilingual WhatsApp NDR rescue agent, multi-tenant rate-limited TMS gateway, AES-256-GCM PII Vault, and Operations Console built for **India AI Open — Round 2 (Forward Deployed Engineer, Build)**.

- **Live URL:** https://dellivery-ndr-rescue.k41gffzfh9nnt.ap-southeast-2.cs.amazonlightsail.com
- **Ops Console Demo Credentials:** `ops@dellivery.in` / `dellivery-ops-2026`
- **Docs:** [Discovery Note (`docs/discovery.md`)](docs/discovery.md) · [Architecture (`ARCHITECTURE.md`)](ARCHITECTURE.md) · [Benchmark Report (`eval/REPORT.md`)](eval/REPORT.md) · [Critique-Hardened Plan (`docs/submission-plan-neon-medium.md`)](docs/submission-plan-neon-medium.md)

## What It Delivers

- **M1. Discovery Note (`docs/discovery.md`):** ≤2-page FDE discovery brief grounded in the 2,000 NDR events and 300 gold conversations.
- **M2. Resilient TMS Integration:** Per-tenant 3-lane preemptive token bucket (30 RPM), AIMD brownout throttling, restart-safe 2-sweep `GET /v1/ndr` reconciliation, owned-only webhook receiver, and write-ahead idempotent outbox surviving `5xx` and response-loss-after-commit grey failures.
- **M3. Multilingual Conversation Agent:** 3-tier cascaded FSM handling English, Hindi (Devanagari), Hinglish, and Tamil (Tamil script), all 5 reason codes, confirmation-before-write, IST Sunday-shift calendar (`today..+3`, never Sunday), 1-reminder cap, polite close on abuse, and instant `STOP` opt-out.
- **M4. Write-back & Timeline:** Exact TMS write-backs (`reattempt`, `address`, `payment-mode`, `rto`, `opt-out`) and immutable per-shipment timeline.
- **M5. Operations Console:** Auth-gated (plain-text escaped, strict CSP) filterable list, live chat, 1-click **Human Takeover / Release** (`control_epoch` fence + `IN_FLIGHT_AMBIGUOUS` warning banner), manual `DLQ` resolution, KPIs (`Rescued/Contacted`, `Rescued/Resolved`, right-censored `Median Time to Resolve`), blended ₹/delivered-rescue telemetry, and redacted PII Audit Drawer.
- **M6. Safety:** 3-Layer AES-256-GCM PII Vault (zero phones/emails/addresses in LLM prompts or logs), pre-audited immutable templates, NFKC/homoglyph-folded policy firewall (zero discount/refund promises), and E.164 versioned HMAC `STOP` global suppression.
- **G1. 300-Conversation Evaluation Harness:** `eval/run_eval.py` measuring gold-action accuracy, invalid pincode trap rejection, zero PII leaks, and blended ₹/delivered-rescue.
- **G2. Per-Brand Configuration:** Configurable tone, allowed actions, and languages with non-overridable safety floor.
- **Bonus (+30 pts):** Pincode serviceability check (`GET /v1/pincodes/{pincode}` with boolean-keyed TTL cache), native Hindi & Tamil scripts, and outbound voice call fallback for no-reply customers.

## Automated Grader Test Hooks

Enabled via `ENABLE_EVAL_HOOKS=true` (returns fail-closed `404` when disabled):

- `POST /api/eval/conversations` — body `{"awb", "tms_api_key"}` → returns `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` — body `{"text"}` → executes agent + inline idempotent TMS write-back → returns `{"messages": [{"text"}]}`

## Local Run

```bash
# Backend + build frontend
uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"
cd frontend && npm install && npm run build && cd ..

# Configure env
cp .env.example .env

# Run single-worker server (enforces exact 30 RPM/tenant token bucket)
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

## Tests & Evaluation

```bash
.venv/bin/pytest -v
.venv/bin/python eval/run_eval.py
```

## Walkthrough Prep Notes

1. **Wrong reschedule role-play:** Acknowledge immediately to Ritu, inspect immutable per-shipment timeline & `outbox_intents` (`idempotency_key`, `logical_decision_seq`, `control_epoch`), isolate root cause (slot extraction vs. IST rollover vs. TMS lag), remediate via authenticated manual Ops write-through, and add a deterministic Tier-0 regression test.
2. **Scoping trade-offs:** See `ARCHITECTURE.md` (lightweight Postgres outbox / in-process limiter / Indian structural PII Vault / immutable templates vs. Temporal / Envoy / Presidio / NeMo Guardrails).
3. **Week 1 rollout metrics:** RTO % delta vs. holdout, first-run re-attempt delivery %, median time-to-resolve + open-age p90, blended ₹/delivered-rescue vs. ₹10 cap, Tier-0 deflection %, PII-leak audit pass rate, and opt-out/escalation rates by brand & language.
