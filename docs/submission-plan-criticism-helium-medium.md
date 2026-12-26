# Technical & Mathematical Critique of `submission-plan-neon-medium.md` (Round 10/10 — Final Audit)

> **Audit Round:** `10/10` (Final Audit) | **Target:** [submission-plan-neon-medium.md](file:///home/blue/Documents/src/aiopen/docs/submission-plan-neon-medium.md) (v3.9)
> **Verdict:** **PASS — 0 open specification flaws remain.**
> **Scope:** Purely technical verification (math/OR, queueing/rate-limits, concurrency, distributed systems, TMS/eval contracts, FSM correctness, cryptography, PII/security, unit economics). Zero project-management commentary.

---

## Resolved & Removed from Round 9

All 4 Round 9 findings are cleanly and completely resolved in v3.9:
1. **`RESOLVED → COLLECTING` vs. Partial Unique Index (`23505`) Race:** Reuse check keyed on `(tenant_id, awb, ndr_id)` under `shipment_state` lock (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT`), with `23505` handled cleanly on `RESOLVED → COLLECTING` (`lines 68, 83, 106`).
2. **Human Takeover vs. `IN_FLIGHT_AMBIGUOUS`:** Takeover cancels only `PENDING` (never-sent) bot intents; `IN_FLIGHT_AMBIGUOUS` intents surface in an Ops Console warning banner fencing conflicting manual writes until reconciled or explicitly overridden (`lines 109, 206, 225, 227`).
3. **Matched-Dwell `L_max`:** Added `(1 - p_noreply) · W_multiturn` to `L_max`, matching `L_inflight`'s `INIT + multi-turn` occupancy phase-for-phase (`lines 93–94`).
4. **`kek_version` Authenticated in `AAD` & Email Scrubbing:** `kek_version` is bound inside AES-GCM `AAD` for both Vault and encrypted eval keys (`lines 64, 141`), and `email_re` (`[\w.+-]+@[\w-]+\.[\w.-]+`) is wired into Layer 2, Layer 3, and Tier-2 outbound checks (`lines 124, 133, 138, 140`).

---

## Open Technical Flaws

**None.** Re-verification of v3.9 confirmed:
- **Math & Economics:** Hierarchical Beta-Binomial shrinkage values (`71.8%` pool mean, `81.6%`, `77.9%`, `51.1%`, `57.8%`), pilot stats (`50.8%` attempt-2, `30.7%` null language, COD `₹199–₹1,649` mean `₹926`), dimensionless retry-aware ROI score ($\mu_{\text{rupee}} = 1.0$, `₹/₹`, surviving-capacity `ρ_eff`, `E[K_b]/(1 - min(p_5xx, 0.9))`), matched-dwell `L_max`, and delivered-rescue $\Delta P/\Delta c$ bands (`0.084` / `0.0204` vs. `0.0097` delivered-rescues/₹, `8.6×` / `2.1×`) are internally consistent and arithmetically exact.
- **API & Eval Contracts:** All TMS endpoints (`GET /v1/ndr?status=open&page=1&per_page=50`, `GET /v1/ndr?awb={awb}&status=open`, `GET /v1/shipments/{awb}`, `POST /v1/shipments/{awb}/{reattempt,address,payment-mode,rto,opt-out}`, `GET /v1/pincodes/{pincode}`, `POST /v1/webhooks`) and Eval hooks (`ENABLE_EVAL_HOOKS=true`, `POST /api/eval/conversations`, `POST /api/eval/conversations/{id}/messages`) match the live sandbox specification and [project-brief.md](file:///home/blue/Documents/src/aiopen/docs/project-brief.md) exactly.
- **Concurrency & Durability:** 3-table global lock order (`shipment_state → conversation → outbox_intent`), micro-tx `SKIP LOCKED` lease claim, partial unique active-conv index + `(tenant_id, awb, ndr_id)` reuse, `pending_reply_payload` + authoritative re-`SELECT` (all terminal/non-terminal states incl. `ABORTED_4XX`), gated `opt_out_turn_hash` replay + `60–120s` TTL, wire-time `opt_out_seq` + `control_epoch` checks, Takeover `PENDING`-only cancel + `IN_FLIGHT_AMBIGUOUS` banner, fenced `DLQ`, and never-abandoned `DLQ_COMPLIANCE_OPTOUT` contain no remaining specification deadlocks, livelocks, or duplicate-write paths (with the OS kernel TCP boundary explicitly stated).
- **Security & Privacy:** Fail-closed `ENABLE_EVAL_HOOKS`, CSPRNG `UUIDv4` `conversation_id`, NAT-safe `EVAL_RATE_LIMIT_PER_IP ≥ 120/min`, immutable UUID `tenant_id` + versioned `KEY_HASH_PEPPER`/`PHONE_PEPPER` (verify-only retirement) + `kek_version`-in-`AAD` AES-GCM, dual-projection `llm_safe_text` history, length-preserving digit map, phone/email-scrubbed raw-first extraction, abort-on-leak Layer 3, outbound nonce/PII guard, read-only NFKC/homoglyph-folded Tier-2 FW (preserving Indic `ZWJ`/`ZWNJ`), `PUBLIC_BASE_URL` `X-Twilio-Signature` HMAC, and plain-text escaping + strict CSP/RBAC in the Ops Console are sound and complete.

---

## Non-Blocking Implementation Verification Notes (Not Spec Flaws)

1. Confirm live sandbox JSON field shapes for `GET /v1/pincodes/{pincode}` (`serviceable`, optional `city`) and `GET /v1/ndr?awb={awb}&status=open` (list vs. wrapper object, pagination fields) via contract tests on startup/CI.
2. Empirically calibrate runtime constants (`κ`, `L_floor`, `W_multiturn`, `D_i`, `inline_deadline_ms`, `EVAL_RATE_LIMIT_PER_IP`) during load/grey-failure integration tests.
3. Enforce strict message-length caps before regex evaluation (e.g., `email_re`, `mob_re`, `land_re`) so adversarial multi-kilobyte inputs cannot incur avoidable CPU spikes.
