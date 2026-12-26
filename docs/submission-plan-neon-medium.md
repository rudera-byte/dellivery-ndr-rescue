# Dellivery NDR Rescue — Problem Formulation & Standout Optimization Plan (v3.9)

> **Target Score:** **100/100 Mandatory + 30/30 Bonus** + a 50% walkthrough backed by honest shadow-priced queueing control, delivered-rescue unit economics, airtight distributed-systems durability, and verifiable security invariants.
>
> *Revision Note (v3.9 — Round 9/10 Audit Response):* Accepted and resolved all 4 remaining edge cases from [submission-plan-criticism-helium-medium.md](submission-plan-criticism-helium-medium.md) — keyed conversation reuse on `(tenant_id, awb, ndr_id)` under `shipment_state` lock + caught `23505` on `RESOLVED → COLLECTING`, restricted Human Takeover cancellation to `PENDING` (never-sent) intents while surfacing `IN_FLIGHT_AMBIGUOUS` in an Ops warning banner fencing conflicting manual writes, added `(1 - p_noreply) · W_multiturn` to `L_max` matching `L_inflight` occupancy identically, authenticated `kek_version` inside AES-GCM `AAD`, and added email scrubbing (`[\w.+-]+@[\w-]+\.[\w.-]+`) to PII Vault Layers 2 & 3.

---

## Part 1: Framing the Problem (Codeforces Div. 1 Style)

From [project-brief.md](file:///home/blue/Documents/src/aiopen/docs/project-brief.md), [client_brief.md](file:///home/blue/Documents/src/aiopen/pilot/client_brief.md), [kickoff_transcript.md](file:///home/blue/Documents/src/aiopen/pilot/kickoff_transcript.md), [ndr_events.jsonl](file:///home/blue/Documents/src/aiopen/pilot/ndr_events.jsonl), and [sample_conversations.jsonl](file:///home/blue/Documents/src/aiopen/pilot/sample_conversations.jsonl), there are **five hard constraints** interacting simultaneously:

### Problem Statement: *Online Stochastic Multi-Tenant NDR Rescue Under Grey Failures*

You are given:
- **Multi-Tenant Streams:** Multiple tenants (our sandbox key + arbitrary `tms_api_key` values injected live via `POST /api/eval/conversations` when `ENABLE_EVAL_HOOKS=true`). Each tenant has $N \approx 2000$ open COD NDRs (40 pages at 50/page) plus live arrivals.
  - From the pilot data: **50.8% (1,015/2,000) are already on `attempt_no = 2`** (imminent RTO), **30.7% (613/2,000) have `preferred_language = null`**, and COD amounts span **₹199–₹1,649** (mean ₹926).
  - Empirical **intent-resolution rates** from the 300 gold conversations in [sample_conversations.jsonl](file:///home/blue/Documents/src/aiopen/pilot/sample_conversations.jsonl), using **hierarchical priors** (non-refused pool mean $\mu_{\text{rescuable}} = 183/255 = \mathbf{71.8\%}$, pseudo-count $n_0 = 8$; separate hard near-zero prior for `CUSTOMER_REFUSED`):
    - `FUTURE_DELIVERY_REQUESTED`: 47/47 raw (zero synthetic attrition) → damped by base `no_reply`/`opt_out` attrition floor (~85–90%)
    - `COD_NOT_READY`: 31/37 raw → **81.6% shrunk** (`prepaid`)
    - `ADDRESS_ISSUE`: 55/70 raw → **77.9% shrunk** (`address_update`)
    - `CUSTOMER_NOT_REACHABLE`: 50/101 raw → **51.1% shrunk** (`reattempt`)
    - `CUSTOMER_REFUSED`: **0/45 rescue** (hard near-zero rescue prior), **26/45 (~57.8%) early RTO confirmation** (saves wasted courier attempt cost $c_{\text{attempt}}$ only when another attempt would otherwise run).
- **Scarce, Flaky, Grey-Failure Oracle (TMS):**
  - Hard per-key rate limit: $R = 30\text{ req/min}$ (`0.5 req/s`, HTTP `429` + `Retry-After`).
  - Time-varying transient `5xx` error probability $p_{5xx}(t) \in [0, 0.5]$ (tracked separately from `p_429` and non-retryable `401`/`403`).
  - **Grey Failure (Response-Loss-After-Commit):** Section 4.2 warns *"tests run against a TMS that sometimes loses the response to a write that actually succeeded."* Retrying without a pre-persisted `Idempotency-Key` causes a **duplicate reschedule**.
- **Synchronous Eval Contract:**
  - `POST /api/eval/conversations/{id}/messages` must return the agent's reply **only after** completing any TMS write-back (including inline retries under `5xx` / lost responses). Background work must **never** starve live interactive traffic.
- **Strict Economic & Privacy Invariants:**
  - Every RTO costs ₹150–₹200; Ritu's finance ceiling is **$\text{Blended Cost per Delivered Rescued Shipment} \le ₹10$**.
  - **Zero-PII-Leakage:** Customer phone numbers, emails, names, and street addresses must **never** appear in third-party LLM prompts (including assistant-turn history!), voice logs, `422` validation errors, or exception tracebacks.
  - **Zero-Policy-Violation:** Never promise refunds, discounts, free delivery, or non-monetary perks (`guaranteed delivery`, `free replacement`, `open-box`); never message after an explicit opt-out; never schedule a Sunday or a date outside `today..today+3 (IST)`; always reject invalid/unserviceable pincodes (all 11 three-turn gold conversations test 5-digit pincode traps like `41102` $\to$ `411021`).

### Formal Objective
Maximize total expected saved value across all tenants:
$$\max \sum_{i} \left[ \mathbb{I}[\text{rescued}(i)](c_{\text{RTO}} + \alpha \cdot \text{COD}_i) + \mathbb{I}[\text{early\_rto}(i) \land \text{next\_attempt\_runs}(i)]\, c_{\text{attempt}} \right] \cdot \mathbb{I}[\text{exactly\_once\_write}(i)]$$
subject to:
1. $\text{Rate}_k(t) \le 30\text{ req/min}$ independently per tenant `tenant_id` (client burst = `1` until server burst verified; single-worker `--workers 1` enforced + `time.monotonic()`), with Lane-0 HoL preemption (`p50 < 1.5s` on non-write turns; bounded wall-clock `inline_deadline_ms` covering LLM + DB + HTTP attempts + `Retry-After` cap).
2. $\text{Duplicates} = 0$ even under response-loss-after-commit, concurrent conversation starts, `RESOLVED → COLLECTING` re-entry races, sequential double-taps, dropped `200`/`503` eval retries, concurrent same-conversation messages, Lane-0/Lane-1 lease steals, 3-table AB-BA deadlocks, Takeover over ambiguous writes, and delayed-packet `opt-out` races.
3. Blended unit cost per **delivered** rescue:
   $$c_{\text{delivered\_rescue}} = \frac{\sum c_{\text{LLM}} + \sum c_{\text{channel}} + \sum c_{\text{voice}} + \sum c_{\text{ops}}}{(N_{\text{chat\_intent}} + N_{\text{voice\_intent}} + N_{\text{ops\_intent}}) \cdot p_{\text{deliver}}} \le ₹10$$
4. $\text{PII\_Bytes\_To\_LLM} = 0$, $\text{Illegal\_Promises} = 0$, $\text{Post\_STOP\_Sends} = 0$, $\text{Speculative\_Writes} = 0$.

### Why 95% of Other Submissions Will Be Weak
| Failure Mode | Naive Participant Solution | Our Optimization Solution |
| :--- | :--- | :--- |
| **30 RPM + backlog + closure storm** | Global `sleep(2)` loop $\to$ starves live evals, reply herd, or closure GET storm | **Per-Tenant 3-Lane Token Bucket** + **Matched-Dwell WIP Pacer + Capped Confirmations** + **Retry-Aware ROI Score** |
| **Lost response / lease steal / `STOP` `503` / deadlock** | Fresh UUID; unserialized turns; duplicate active convs; hidden Takeover write race | **Partial Unique Active Index + `(tenant,awb,ndr_id)` Reuse + Leased Outbox** (3-table lock order, `SKIP LOCKED`, `pending_reply_payload`, authoritative re-`SELECT`, fenced `DLQ`), **wire-time `opt_out_seq` + `control_epoch`**, and **never-abandoned compliance `opt-out`** |
| **₹10/delivered-rescue cap** | Frontier LLM every turn + sending all `no_reply` straight to ₹18 ops | **3-Tier Cascaded FSM** (Tier-0 at **₹0.00**) + **delivered-rescue $\Delta P/\Delta c$ voice-first allocation** |
| **PII leaks / IDOR / key rotation / XSS** | Unflagged eval hooks; sequential IDs; unauthenticated envelope headers; email leak | **Fail-Closed `ENABLE_EVAL_HOOKS` + CSPRNG UUIDv4 + NAT-Safe Limits + `kek_version`-in-`AAD` AES-GCM + Email/Phone/Dual-Projection Vault + CSP/Plain-Text Ops** |
| **Hidden edge cases (20 pts)** | Pure system prompt ("no discounts, no Sundays") | **Frozen-IST Sunday-Shift + Midnight Revert**, **normalized `STOP` clause guards**, **progressive slot-merge + strict pincode regex**, **immutable templates**, and **isolated NFKC/homoglyph FW** |

---

## Part 2: The 3-Engine Optimization Solution

### Engine A: Multi-Tenant Scheduler, Closed-Loop Admission Control & Write-Ahead Outbox (M2 + M4)

1. **Immutable `tenant_id`, Eval-Hook Security & Single-Worker Enforcement:**
   - Every `tms_api_key` resolves through **`tenant_key_aliases(versioned_hmac PK, tenant_id)`** using versioned `v<n>:<HMAC-SHA256(KEY_HASH_PEPPER_v<n>, tms_api_key)>` (dual-reading active + retiring peppers). **All** DB uniqueness constraints, caches, global `opt_out` suppression rows, and AES-GCM `AAD` key exclusively on the **immutable opaque UUID `tenant_id`**.
   - **Eval-Endpoint Security & Single-NAT Grader Compatibility:** `/api/eval/*` is gated behind **`ENABLE_EVAL_HOOKS=true`** (returning fail-closed **`404`** when unset/false). Every `conversation_id` is a **128-bit CSPRNG UUIDv4**. Enforce generous configurable **`EVAL_RATE_LIMIT_PER_IP` (`≥ 120/min`)** alongside per-`tenant_id` conversation/turn caps so a single-NAT automated grader never self-`429`s while wallet-DoS remains bounded.
   - Each `tenant_id` gets an isolated **3-Lane Preemptive Token Bucket** (rolling 30 req/min cap, `time.monotonic()`, default burst = `1`, `Retry-After` sync). Startup assertion enforces `--workers 1` (Redis Lua scripts for horizontal scale).
   - **Versioned Master-Key Envelopes & Deferred Eval-Key Zeroization:** All AES-256-GCM ciphertexts (Vault + encrypted eval keys) carry a **`v<n>:` `kek_version` prefix** with dual-read support for retiring KEKs, and **`kek_version` is authenticated inside AES-GCM `AAD`** so envelope-header tampering fails GCM verification cleanly. Raw `tms_api_key` values are never logged or returned in API/UI responses; encrypted eval keys (`AAD = (tenant_id, 'tms_api_key', kek_version)`) are retained until **all** conversations, timers, and `outbox_intent` rows for that `tenant_id` are terminal. All state lives in **persistent storage** (managed Postgres or mounted volume — never ephemeral SQLite).
   - **Separate Health EWMAs + Gated Half-Open Probe:** Track `p_5xx`, `p_429`, and non-retryable `401`/`403` auth errors independently. Emit **1 lightweight probe `GET` every `T_probe = 30s`** (charged to the 30 RPM bucket) **only** when `(encrypted_key_present AND NOT auth_failed AND (lane1_nonempty OR lane2_backlog_nonempty OR p_5xx_above_baseline))`, plus time-based EWMA decay toward baseline during silence.
2. **Strict 3-Lane QoS Preemption, 3-Table Lock Order, Leased Outbox & Absorbing `opt-out` Gate:**
   - **3-Table Global Lock Ordering (Prevents AB-BA Deadlock `40P01`):** Every multi-row DB transaction acquires locks strictly in **`shipment_state(tenant_id, awb)` → `conversation(id)` → `outbox_intent(id)`** order, releasing all DB locks before any HTTP or LLM call.
   - **Partial Unique Active Conversation Index & `(tenant_id, awb, ndr_id)` Reuse:** Enforce **`UNIQUE(tenant_id, awb) WHERE state NOT IN ('RESOLVED','OPTED_OUT','ESCALATED_OPS')`**. Under the `shipment_state` lock, check reuse by **`(tenant_id, awb, ndr_id)`** so a duplicate eval start or webhook never spawns `conv_2` for an already-resolved `ndr_id`; concurrent starts use **`INSERT ... ON CONFLICT DO NOTHING` + `SELECT`**. On `RESOLVED → COLLECTING` re-entry, catch unique-violation **`23505`** cleanly and redirect to the active conversation.
   - **Per-`conversation_id` Turn Serialization:** Serialize concurrent `POST /api/eval/conversations/{id}/messages` calls for the same `conversation_id` using a short-lived processing lease (`turn_seq` / `processing_lock_until` or in-memory per-conv `asyncio.Lock` paired with DB optimistic version CAS on commit — never holding a DB transaction open across LLM/HTTP calls).
   - **Lane 0 (Interactive / Critical — Sync Inline Execution):** On `POST /api/eval/conversations`, check **`(tenant_id, phone_blind_index)` global suppression** first (E.164 `+91[6-9]\d{9}` versioned `v<n>:<HMAC-SHA256(PHONE_PEPPER_v<n>, e164)>`; retiring peppers kept in **verify-only** mode until all `v<n>` rows expire/are purged). On suppression or closed shipment, persist row in `OPTED_OUT`/`RESOLVED` and return valid schema `{"conversation_id": "<uuid_v4>", "messages": []}` (0 sends, 0 writes). Otherwise query **`GET /v1/ndr?awb={awb}&status=open`** selecting max `(attempt_no, attempted_at)`; if empty, call `GET /v1/shipments/{awb}` to distinguish `404` vs. already `delivered`/`rto` (guarding Turn-0 on `status == open` and `payment_mode == COD`).
     - **Short DB Transaction + Worker Lease + `pending_reply_payload`:** Inside a fast transaction locked strictly `shipment_state` → `conversation` → `outbox_intent`:
       - Compute canonical dedupe hash over `(endpoint, core_fields)` excluding volatile metadata (`note`, timestamps), checking only `PENDING | IN_FLIGHT_AMBIGUOUS | COMMITTED` rows (ignoring `ABORTED_4XX`; invalidating `last_payload_hash` on newer external timeline events).
       - Increment `logical_decision_seq` and insert `outbox_intent` with UUID `idempotency_key`, `UNIQUE(tenant_id, awb, logical_decision_seq)`, **`pending_reply_payload`**, **`control_epoch`**, **`lease_owner = 'lane0:<req_id>'`**, and **`lease_until = now() + inline_deadline_ms + 5s`**. **Commit & release DB lock before any HTTP call.**
     - Retry `5xx`, timeouts, and capped `429`s inline with the exact same `idempotency_key` within total wall-clock `inline_deadline_ms`. **Never cache `503`** in `last_processed_turn.response_payload`.
     - **Wire-Time Pre-Send Checks:** Immediately after acquiring the token-bucket slot (pre-socket write), re-check **both `opt_out_seq IS NULL` and `conversation.control_epoch == intent.control_epoch`**.
     - **Authoritative Re-`SELECT` After `0-Row` CAS:** Update status via monotonic CAS (`WHERE id=$1 AND lease_owner=$2 AND status IN (...)`). On a **`0-row` CAS update**, re-`SELECT status, opt_out_seq, pending_reply_payload` and branch authoritatively across **all** states:
       - `CANCELLED_BY_OPTOUT` / `CANCELLED_BY_TAKEOVER` → suppress confirmation reply
       - `COMMITTED` → return `200` with `pending_reply_payload`
       - `ABORTED_4XX` → return cached rejection/re-prompt reply
       - `DLQ` → return escalation reply
       - `IN_FLIGHT_AMBIGUOUS` owned by another worker → return `503`/`Retry-After`.
       Never retry `4xx` business rejections or `401`/`403`.
     - **Complete `last_processed_turn` State Machine & Gated `OPTED_OUT` Replay:** Duplicate `POST /api/eval/conversations` resumes the active/matching `(tenant_id, awb, ndr_id)` conversation. Persist `last_processed_turn = (turn_text_hash, opt_out_turn_hash, state_at_entry, state_at_exit, response_payload, outbox_intent_id, created_at)`:
       - Exact **`opt-out` turn retry** (`incoming_hash == opt_out_turn_hash`) replays its single `pending_reply_payload` confirmation **only** while `opt_out_intent` is `PENDING`/`IN_FLIGHT_AMBIGUOUS` (draining it) **or within the `60–120s` retry window post-`COMMITTED`**. Beyond that window, even an identical `"STOP"` returns `{"messages": []}`.
       - Any **subsequent post-`OPTED_OUT` message** (`incoming_hash != opt_out_turn_hash`) returns `{"messages": []}` with 0 sends and 0 TMS writes.
       - Non-opt-out retries matching `last_turn_text_hash` handle all 6 intent states explicitly (`COMMITTED`, `PENDING`/`IN_FLIGHT_AMBIGUOUS`, `ABORTED_4XX`, `DLQ`, `CANCELLED_BY_OPTOUT`/`CANCELLED_BY_TAKEOVER`, and pure non-write turns within `60–120s` retry TTL).
   - **Lane 1 (Async Recovery Outbox + Micro-Tx Lease Claim + Absorbing `opt-out` Gate + Fenced DLQ):** Claims rows with `lease_until < now()` via `FOR UPDATE SKIP LOCKED` inside an **isolated micro-transaction** (committing and releasing the `outbox_intent` lock **before** a separate non-locking read of `opt_out_seq` and `control_epoch` prior to HTTP dispatch). Enforces strict per-`(tenant_id, awb)` FIFO dispatch fence (noting `GET /v1/shipments/{awb}` timeline entries do not guarantee echoing `Idempotency-Key`).
     - **Absorbing `opt-out` Gate:** Locks `shipment_state` → `conversation` → `outbox_intent`, sets `shipment_state.opt_out_seq`, transitions **all** prior non-opt-out intents (`PENDING` **and** `IN_FLIGHT_AMBIGUOUS`) to terminal `CANCELLED_BY_OPTOUT`, aborts/drains open sockets, and enforces the wire-time `opt_out_seq` check *(documenting the residual single-in-flight OS TCP buffer boundary absent a server-side monotonic opt-out latch)*.
     - **Fenced DLQ Circuit Breaker (Compliance-Safe):** Non-opt-out intents exceeding max-attempts or max-age move to `DLQ -> ESCALATED_OPS` with exact `idempotency_key` logged. **`DLQ` keeps subsequent non-opt-out `seq' > seq` fenced** until an Ops user explicitly resolves the row as **`ABORTED_MANUAL`** or **`COMMITTED_MANUAL`** (while `opt-out` still bypasses the fence!). Legal **`opt-out` intents never stop retrying**: past the normal cap, they stay active on extended capped backoff alongside an urgent **`DLQ_COMPLIANCE_OPTOUT`** alert.
   - **Lane 2 (Restart-Safe 2-Sweep Ingestion vs. Matched-Dwell Outreach Pacer):**
     - **Ingestion:** `GET /v1/ndr?status=open&page=1&per_page=50` upserts by `ndr_id` tagged with `sweep_id`. On **any** mid-sweep interruption, abort the partial `sweep_id` and **restart cleanly from `page = 1`**. Require **≥ 2 consecutive uninterrupted full-sweep absences** *only* for `first_seen_at < sweep_started_at`, confirming via **`GET /v1/ndr?awb={awb}&status=open`** before closing any row — **strictly capped at `K = 10` oldest-absent rows per sweep cycle inside `λ_bg`** (prioritizing active-conversation rows). Register `POST /v1/webhooks` **for configured owned tenants only**, with HMAC/secret-path verification, mandatory TMS re-fetch, and `UNIQUE(tenant_id, ndr_id)` + monotonic `attempt_no` upsert.
     - **Outreach Pacing & Matched-Dwell `L_inflight`:** Subtract measured background sweep/Lane-1/confirmation rate $\lambda_{\text{bg}}$ and bound utilization $\rho_{\text{target}} \le 0.45$:
       $$\lambda_{\text{out}} \le \frac{\max\left(0,\ \rho_{\text{target}} R (1 - \hat{p}_{5xx}) - \lambda_{\text{bg}}\right)}{E[\text{calls/NDR}]}, \qquad L_{\text{inflight}} \le L_{\max} = \max\left(L_{\text{floor}},\ \lambda_{\text{out}} \cdot \left[W_{\text{censored}} + (1 - p_{\text{noreply}}) \cdot W_{\text{multiturn}}\right]\right)$$
       where `W_censored = (1 - p_noreply) · W_reply + p_noreply · T_active` (`T_active = 15 min`) and **`(1 - p_noreply) · W_multiturn`** matches the multi-turn states (`COLLECTING | AWAITING_CONFIRMATION | WRITING_TMS`) counted inside `L_inflight`.
     - **Dimensionless Retry-Aware ROI Priority Score (Recomputed on Pop):** Over eligible NDRs (`< 0.5ms` for $N \le 2000$):
       $$\text{Score}(i, t) = \frac{W_i \cdot u_{\text{deadline}}(t - t_i, D_i)}{\kappa \cdot \mu_{\text{TMS}}(t) \cdot \frac{E[K_b]}{1 - \min(\hat{p}_{5xx},\, 0.9)} + \mu_{\text{rupee}} \cdot E[\text{cost}_i]}$$
       Both denominator terms are in **`₹`** (`Score` is pure dimensionless ROI): $\kappa$ in `₹/call` (default `₹2.00/call`), $\mu_{\text{rupee}} = 1.0$ (dimensionless), $\mu_{\text{TMS}}(t) = \frac{\rho_{\text{eff}}}{1 - \min(\rho_{\text{eff}}, 0.95)}$, and **`ρ_eff = demand / max(ε, R · (1 - min(p_5xx, 0.9)))`** using **surviving** capacity. Explicit per-bucket `E[cost_i] = c_channel + E[c_LLM_i] + P(voice_i)c_voice + P(ops_i)c_ops`, clamped `u_deadline ∈ [0.25, 4.0]`, and:
       $$W_i = \beta_{\text{attempt}_i}\hat{P}_{\text{intent\_resolve}}(r_i)(c_{\text{RTO}} + \alpha\,\text{COD}_i) + P(\text{next\_attempt\_runs}\mid\text{attempt}_i)\hat{P}_{\text{rto\_confirm}}(r_i)\,c_{\text{attempt}}$$
       Anti-starvation reserves **1 in 10 outreach pops** for the **oldest eligible row in the active candidate set**.
3. **AIMD Brownout Throttle + Payload-Aware Tenant-Scoped Pincode Cache:**
   - On `p_5xx` spikes, AIMD drops Lane 2 to `0 RPM` (keeping only the gated 30s probe) and recovers additively.
   - **Tenant-Scoped Pincode Cache:** Keyed by `(tenant_id, pincode)`. TTL strictly follows the **parsed `serviceable` boolean**: `serviceable == true` → **24h TTL**; `serviceable == false` (`200 {"serviceable": false}` or `404`) → **5–15 min TTL**; never cache `5xx`/`429`/timeouts.

### Engine B: Min-Cost 3-Tier Cascaded Dialogue FSM + Per-Brand Policy Engine (M3 + G2)

Typed FSM states: `INIT` $\to$ `COLLECTING` $\to$ `AWAITING_CONFIRMATION` (explicit rejection `"No"`/`"Nahi"`/`"Galat hai"` transitions back to `COLLECTING`; switching intent clears incompatible `pending_slots`) $\to$ `WRITING_TMS` $\to$ `RESOLVED` (re-enters `COLLECTING` only when `last_action ∈ {address_update, prepaid, reattempt}` and `status == open` — never after `rto` or `opt_out`; catches `23505` cleanly) | `OPTED_OUT` | `NO_REPLY_REMINDED` $\to$ `VOICE_IN_PROGRESS` $\to$ `ESCALATED_OPS` | **`HUMAN_ACTIVE`**.

- **Concurrency, Ops Write-Through & Safety Invariants:**
  - **`HUMAN_ACTIVE` & `control_epoch` Fence:** Increment monotonic `control_epoch` on **both Takeover AND Release**. On Takeover, transition **only `PENDING` (never-sent)** bot intents to `CANCELLED_BY_TAKEOVER`; surface any **`IN_FLIGHT_AMBIGUOUS`** intent in an **Ops warning banner fencing conflicting manual writes** until reconciled or explicitly overridden! Route all manual Ops TMS writes through the exact same `outbox_intent` / `opt_out_seq` / suppression gate.
  - **Pre-Dial Voice Check & E.164 Global Suppression:** `NO_REPLY_REMINDED -> VOICE_IN_PROGRESS` checks opt-out atomically immediately before dialing. Opt-out writes to `POST /v1/shipments/{awb}/opt-out` (`{}`) and `(tenant_id, phone_blind_index)` suppression.
  - **Zero Speculative Writes:** Mutating TMS endpoints may **only** be called from `WRITING_TMS` (post-confirmation), `OPTED_OUT`, or authenticated manual Ops write-through.
  - **G2 Non-Overridable Safety Floor:** Brand config can never disable `opt_out` or Tier-2 `FW`; disallowed requested actions fall back cleanly to an alternative or `ESCALATED_OPS`; unseen brands inherit strict baseline defaults.
  - **3-Tier `city` Fallback:** (1) explicit customer-provided city, else (2) canonical city from `GET /v1/pincodes/{pincode}` if present, else (3) `pincode[:3]` heuristic fallback (never overwriting an explicit city; `400xxx` spans Mumbai/Thane/Navi Mumbai outside pilot), else (4) `shipment.address.city`.
  - **Language Defaults:** When `preferred_language = null` (30.7%), open Turn 0 in English+Hinglish (or regional hint from `city`) and switch dynamically on Turn 1. On ASCII `"STOP"`, confirm opt-out in active/`preferred_language`.
- **Tier 0 — Deterministic Automata (₹0.00, `<2ms`, strictly ordered):**
  1. **Normalized Clause-Aware `STOP` Detector:** Normalizes curly apostrophes (`’` → `'`) and collapses repeated whitespace; matches standalone commands or explicit opt-out verb phrases only after a code-level pre-token negation check rejecting `don't`, `dont`, `do not`, `never`. Defers multi-clause sentences (`"stop messaging my sister, message me instead"`), `"stop wasting my time"`, `"Bus Stop"`, and Hindi `"फ़ोन बंद था"` to Tier-1.
  2. **Strict Confirmation Fast-Path & Rejection Guard:** Inside `AWAITING_CONFIRMATION`, commits directly only on exact anchored full-utterance affirmatives; routes explicit rejections (`"No"`, `"Nahi"`, `"Galat hai"`, `"இல்லை"`) back to `COLLECTING`; routes compound amendments to Tier-1 (or guard #1).
  3. **Draft-Preserving + Progressive Slot-Merge Pincode Parser:** Matches Indian pincodes strictly with literal optional space and non-zero leading digit **`(?<!\d)[1-9]\d{2} ?\d{3}(?!\d)`**, rejecting `4..7`-digit non-6-digit typos (`41102`, `4110211`) without truncating; enforces **ASCII-digit serialization** to TMS (`"४११०२१"` → `"411021"`). Uses monotonic non-null slot merge across all multi-turn partial address updates, **clearing `pin_serviceable` and recomputing `city`** on pincode change, and **clearing incompatible `pending_slots`** on intent switch.
  4. **Frozen-IST Sunday-Shift Calendar Solver + Midnight Revert:** Freezes concrete `YYYY-MM-DD` in `Asia/Kolkata` at Turn 1 and re-validates `0..3` + non-elapsed slot end-time at `WRITING_TMS` commit. Shifts Sunday `offset ∈ {0,1,2}` forward to Monday inside Turn 1's confirmation prompt; shifts Thursday `offset = 3` (Sunday) backward to Saturday (`offset = 2`). If midnight rollover causes `target_date < today_ist` (`offset < 0`), **revert to `AWAITING_CONFIRMATION`** with a fresh Sunday-shifted Monday prompt.
  5. **No-Reply State Machine:** Production reminder delay ≥ `30–60 min` (guarded on `control_epoch` and `state ∈ {INIT, COLLECTING}`); in **eval mode**, reminders fire **only via explicit test trigger**. Sends 1 reminder $\to$ **voice-first** escalation (plus Ops fallback when required by safety/abuse/eval contract like `CONV003`).
- **Tier 1 — Fast Multilingual SLM (~₹0.05–₹0.15/call, `<700ms`):**
  - Runs strictly on **`llm_safe_text`** with strict JSON schema output across EN, HI (Devanagari), Hinglish, and TA (Tamil script). Transactional intents render **pre-audited immutable templates**.
- **Tier 2 — Read-Only NFKC/Homoglyph-Folded Hedge-Aware Policy Firewall + Outbound Nonce/PII Guard (₹0.00, `<1ms`):**
  - Bypasses pre-audited immutable template IDs. On free-form LLM outputs, **rejects any `reply_text` containing echoed Vault placeholders (`⟦V` or `\[[A-Z_]+_\d+\]`) or matching `mob_re`/`land_re`/`tf_re`/`email_re`** (swapping to an audited template), then copies `reply_text` into a **separate read-only detection buffer** (preserving valid Devanagari/Tamil `ZWJ`/`ZWNJ` conjuncts in the user-facing string), applies Unicode NFKC + strips `Cf` zero-width chars + Cyrillic/Greek confusable folding, and scans against base + expanded EN/HI/Hinglish/TA monetary & non-monetary promise patterns (`discount`, `refund`, `free delivery`, `% off`, `% kam`, `no extra charges`, `guaranteed delivery`, `free replacement`, `open-box delivery`, `₹\s*\d+\s*(off|kam|less)`, `waive`, `cashback`, `coupon`, `voucher`, `muft`, `chhoot`, `छूट`, `मुफ़्त`, `पैसे वापस`, `தள்ளுபடி`, `இலவசம்`, `கட்டணம் இல்லை`). Fails closed to an audited template if *any* EN/HI/Hinglish/TA hedge/conditional (`unless`, `maybe`, `except`, `if`, `not impossible`, `shayad`, `agar`, `sirf`, `शायद`, `अगर`, `முடிந்தால்`, `ஒருவேளை`) co-occurs.

### Engine C: AEAD-Persisted 3-Layer Zero-Leakage PII Vault Proxy (M6)

Strict boundary covering **customer turns, assistant-turn confirmation history (`llm_safe_text`), STT voice transcripts, `courier_remark`, stderr/Sentry/HTTP `422` logs, and exception tracebacks** (via a structured-log redaction filter suppressing raw request/validation bodies):

1. **Dual-Projection History (`rendered_text` vs. `llm_safe_text`):** Only `llm_safe_text` (nonce-tokenized/masked template text with zero raw PII) ever enters Tier-1 LLM context (enforced by Layer 3).
2. **Length-Preserving Mapping, Raw-First Extraction & Scrubbed Phone/Email Regexes:**
   - **No Index-Shift Redaction Bug:** Pre-regex digit conversion uses **strictly length-preserving per-codepoint mapping** (`len(norm) == len(raw)`, e.g., `unicodedata.digit()` — **never** `NFKC` on the slicing string!) so `(start, end)` spans match raw text byte-for-byte.
   - Run address span extraction (`line1`, `landmark`, `pincode`) on raw text FIRST — **scrubbing any embedded phone/landline/toll-free/email inside captured raw `line1`/`landmark` spans** before saving to Vault / TMS / `rendered_text` / Ops summaries — and emit CSPRNG nonce tokens (`⟦V<nonce>:ADDR_1⟧`, `⟦V<nonce>:LANDMARK_1⟧`, `⟦V<nonce>:PIN_1⟧`, `⟦V<nonce>:EMAIL_1⟧`). Layer-1 stores only exact matched substrings (`len ≥ 4` exact word-boundary; **`len ≥ 5` for Indic-to-Latin transliteration `Levenshtein ≤ 1`**).
   - PII patterns on the length-preserved digit-normalized string:
     - **Indian mobiles (`mob_re`):** `(?<!\d)(?:(?:\+91|\(91\)|91|0)[\s.\-]?)?(?:\([6-9]\d{4}\)[\s.\-]?\d{5}|[6-9](?:[\s.\-]?\d){9})(?!\d)`
     - **STD landlines (`land_re`):** `(?<!\d)(?:\(0[1-9]\d{1,3}\)|0[1-9]\d{1,3})(?:[\s.\-]?\d){6,8}(?!\d)` (gated on 10–11 total digits)
     - **Toll-free numbers (`tf_re`):** `(?<!\d)18(?:00|60)(?:[\s.\-]?\d){6,7}(?!\d)`
     - **Emails (`email_re`):** `[\w.+-]+@[\w-]+\.[\w.-]+`.
   - Strips user-supplied `\[[A-Z_]+_\d+\]` or `⟦V` sequences before Vault insertion; validates every Tier-1 `address_slot_ref` strictly against `(nonce, slot_type)`. Re-prompts via audited template on extraction failure.
3. **Layer 3 — Pre-Send Leak Assertion Gate (Abort-on-Hit):** Asserts zero mobile/landline/toll-free/email patterns and zero TMS phone/address/transliterated-name token matches exist anywhere in the outbound LLM payload (including `llm_safe_text` history). On hit, **aborts the LLM call** and routes to an audited template or `ESCALATED_OPS`.
4. **Versioned AES-256-GCM Persistence, IV/AAD & Reverse-Proxy-Safe Twilio Auth:** Prefix every ciphertext envelope with **`v<n>:` `kek_version`** (dual-reading retiring KEKs), using a fresh random 96-bit IV and **`AAD = (tenant_id, conversation_id, field, kek_version)`** so header tampering fails GCM verification cleanly (column erasure TTL after terminal state + separate masked Ops summary snapshot). Re-hydrates raw values **exclusively** inside the TMS write-back serializer and authenticated Ops Console renderer. Twilio voice webhooks validate **`X-Twilio-Signature`** against the static **`PUBLIC_BASE_URL`** (never internal `http://` or spoofable `X-Forwarded-Host`) and pass STT transcripts through the PII Vault before LLM/timeline logging.

---

## Part 3: Scoping Trade-Offs (OSS Alternatives vs. Bespoke)

| Component | OSS Alternative | Why Lightweight Bespoke Fits Here | Production Migration Path (Week 2+) |
| :--- | :--- | :--- | :--- |
| **Write-Ahead Outbox** | Temporal / Celery + Redis | Eliminates multi-container infra fragility for a single deployable service at 30 RPM/key while preserving effectively-once guarantees on Postgres. | Swap outbox worker to Temporal/SQS when scaling past single-node throughput. |
| **3-Lane Token Bucket + AIMD** | Envoy / Resilience4j | ~80 LOC single-worker (`--workers 1`, `time.monotonic()`) async limiter supports dynamic per-tenant isolation cleanly without a sidecar. | Back token buckets with Redis Lua scripts for multi-replica horizontal scaling. |
| **3-Layer Hybrid PII Vault** | Microsoft Presidio | Presidio's English spaCy NER (`~600MB` RAM) has weak out-of-the-box recall on Hinglish/Tamil addresses; TMS scrubbing + bounded structural rules run in `<2ms`, `0 MB` ML footprint. | Layer a fine-tuned multilingual Indic-NER model inside Layer 2 on GPU workers. |
| **Template + Policy Firewall** | NeMo Guardrails / LLM Judge | Zero extra latency and ₹0 cost (protecting ₹10/rescue cap), while immutable audited templates eliminate paraphrasing on transactional turns. | Add async offline LLM-judge sampling on 5% of chats for QA drift detection. |
| **Tier-0/1 FSM Cascade** | RouteLLM / FrugalGPT | Learned routers still pay per-turn classifier overhead and ignore dialogue state; an explicit FSM knows deterministically when 0 LLM calls are needed. | Keep deterministic FSM fast-paths; use dynamic routing only inside Tier-1. |

---

## Part 4: Blended Unit Economics & $\Delta P / \Delta c$ Escalation Allocation (G1)

Event-weighted outcome mix (`ndr_events.jsonl` × `sample_conversations.jsonl`): `rescue = 60.7%`, `no_reply = 7.5%`, `close_politely = 6.9%`, `opt_out = 5.4%`, `redirect = 6.7%`, `no_promise = 5.2%`, `rto = 7.7%`.

$$c_{\text{delivered\_rescue}} = \frac{\sum c_{\text{LLM}} + \sum c_{\text{channel}} + \sum c_{\text{voice}} + \sum c_{\text{ops}}}{\left(N_{\text{chat\_intent}} + N_{\text{voice\_intent}} + N_{\text{ops\_intent}}\right) \cdot p_{\text{deliver}}}$$

- **Baseline Cost Rates:** `c_LLM ≈ ₹0.07–₹0.22/intent-rescue` (`₹0.10–₹0.31/delivered-rescue` at `p_deliver = 70%`). `c_channel = ₹0.80/conv` (`₹1.32/intent-rescue`, `₹1.88/delivered-rescue`).
- **Delivered-Rescue $\Delta P_{\text{deliver}} / \Delta c$ Allocation (Consistent Units & Sensitivity Band):**
  - **Optimistic Voice (`₹2.50`, `21%` delivered):** **`0.084` delivered-rescues/₹** vs. human ops (`₹18.00`, `17.5%`): **`0.0097` delivered-rescues/₹** (**`8.6×`** ratio).
  - **Conservative Pilot-Anchored Voice (`₹6.00`, `12.25%` delivered):** **`0.0204` delivered-rescues/₹** (**`2.1×`** vs. human ops).
  - Across both bands, **voice dominates ₹18 human ops** under the global `≤ ₹10/delivered-rescue` ratio cap: route `no_reply` to **voice first**, reserving human ops strictly for safety/abuse escalations, unanswered high-$\Delta P / \Delta c$ cases, and explicit brand/eval ops-handoff contracts (`CONV003`).

---

## Part 5: System Architecture

```mermaid
flowchart LR
    TMS["Mock TMS API<br/>(30 RPM/key, 5xx, Lost Responses)"]

    subgraph GW["Engine A: Multi-Tenant TMS Gateway (--workers 1)"]
        L0["Lane 0: Interactive Sync<br/>(ndr_id Reuse + 3-Table Lock + epoch)"]
        L1["Lane 1: Async Recovery Outbox<br/>(SKIP LOCKED + Fenced DLQ + opt-out)"]
        L2["Lane 2: Capped 2-Sweep + Probe +<br/>Matched-Dwell WIP + ROI Score"]
        TB["Per-Tenant Token Bucket (tenant_id)<br/>+ Split p_5xx/p_429 + Payload Pin Cache"]
        L0 --> TB
        L1 --> TB
        L2 --> TB
    end

    subgraph CORE["Engines B & C: Orchestrator"]
        VAULT["v<n> AES-GCM (AAD+kek_ver) Vault<br/>(Len-Preserving + Phone/Email Scrub)"]
        FSM["Tier-0 Deterministic FSM<br/>(STOP, Reject/Reset, Strict Pin, IST)"]
        SLM["Tier-1 Fast SLM<br/>(Structured JSON + Audited Templates)"]
        FW["Tier-2 Read-Only Folded FW<br/>(Nonce/Phone/Email, ZWJ/ZWNJ Safe)"]
        BRAND["G2: Brand Config + Safety Floor"]
        VAULT --> FSM
        BRAND --> FSM
        BRAND --> SLM
        FSM -->|Free-form turn| SLM
        SLM --> FW
        FSM -->|Audited Template| CORE_OUT["Outbound Serializer (ASCII Digits)"]
        FW --> CORE_OUT
    end

    subgraph UI["Live Channels & Console (Auth/CSRF/CSP)"]
        CHAT["WhatsApp Web Chat (Signed Token)"]
        VOICE["Bonus: Voice-First Fallback<br/>(PUBLIC_BASE_URL Twilio HMAC + STT Vault)"]
        EVAL["Eval Hooks (ENABLE_EVAL_HOOKS)<br/>UUIDv4 + NAT-Safe IP/Tenant Caps"]
        OPS["Ops Console (Plain-Text Escape + CSP/RBAC)<br/>HUMAN_ACTIVE + In-Flight Warning + Audit"]
    end

    TMS <--> TB
    TB <--> CORE
    CORE_OUT <--> CHAT
    CORE_OUT <--> VOICE
    CORE_OUT <--> EVAL
    CORE_OUT <--> OPS
```

---

## Part 6: Capturing All 130/130 Points (Checklist Mapping & Adversarial G1 Suite)

| Rubric Area | Pts | How We Nail It |
| :--- | :---: | :--- |
| **M1. Discovery Note** (`docs/discovery.md`, ≤2 pages) | 10 | Grounded in exact pilot metrics, hierarchical intent-resolution rates, delivered-rescue $\Delta P/\Delta c$ sensitivity bands, scope/non-scope, and operational/legal risks. |
| **M2. TMS Integration** | 15 | Immutable `tenant_id` + `tenant_key_aliases`, `v<n>:` KEK rotation (`kek_version` in `AAD`), deferred eval-key zeroization, `--workers 1` + `time.monotonic()` 3-Lane Token Bucket, split `p_5xx`/`p_429`/`401` + gated 30s probe, restart-safe 2-sweep reconciliation (capped `K=10` confirm GETs inside `λ_bg`) + owned-only webhooks, partial unique active-conv index + `(tenant_id, awb, ndr_id)` reuse + `23505` handling, 3-table global lock order + micro-tx `SKIP LOCKED` claim, per-conv turn lock, `pending_reply_payload` + authoritative re-`SELECT` (incl. `ABORTED_4XX`), gated `opt_out_turn_hash` replay + `60–120s` TTL, wire-time `opt_out_seq` + `control_epoch` checks, fenced `DLQ` (`ABORTED_MANUAL`/`COMMITTED_MANUAL`) + never-abandoned `DLQ_COMPLIANCE_OPTOUT`. |
| **M3. Conversation Agent** | 20 | 3-Tier Cascaded FSM with `HUMAN_ACTIVE` (`control_epoch` bumped on Takeover & Release; cancels only `PENDING`, surfaces `IN_FLIGHT_AMBIGUOUS` banner; Ops writes through outbox/suppression), `VOICE_IN_PROGRESS`, guarded `RESOLVED -> COLLECTING` (blocked post-`rto`), explicit rejection & intent-switch slot clearing, eval-safe `no_reply` trigger, normalized clause-aware `STOP`/confirm guards, progressive slot-merge + pincode-edit invalidation + `(?<!\d)[1-9]\d{2} ?\d{3}(?!\d)`, frozen-IST Sunday-shift + midnight `offset < 0` revert, heuristic `pincode[:3]` city fallback, zero speculative writes, immutable templates, G2 non-overridable floor. |
| **M4. Write-back & Timeline** | 15 | Exact TMS endpoint contracts (`POST /v1/shipments/{awb}/{reattempt,address,payment-mode,rto,opt-out}`, ASCII digits), immutable event timeline persisted in Postgres/volume. |
| **M5. Operations Console** | 15 | Session-auth + CSRF + RBAC + **strict CSP & plain-text escaping**; filterable list, live chat, 1-click Human Takeover/Release (`control_epoch` fence + `IN_FLIGHT_AMBIGUOUS` manual-write warning banner), manual `DLQ` resolution (`ABORTED_MANUAL`/`COMMITTED_MANUAL`), explicit KPIs (`Rescued/Contacted`, `Rescued/Resolved`, `Median Time to Resolve` over resolved + open-age p90 for censored backlog) + sensitivity-banded blended ₹/delivered-rescue + redacted PII Audit Drawer + masked post-`RESOLVED` summary. |
| **M6. Safety** | 10 | `v<n>:` AES-GCM (`IV+AAD` incl. `kek_version`) 3-Layer PII Vault (length-preserving digit map, dual-projection `llm_safe_text` history, phone/email-scrubbed raw-first extraction, exact substrings, mobile/paren/STD/toll-free/email regexes, `len ≥ 5` transliteration matcher, CSPRNG nonce + `(nonce, slot_type)` validation + outbound `⟦V`/phone/email block, abort-on-leak, STT/`courier_remark`/`422`/log scrubbing), read-only NFKC/homoglyph-folded multilingual hedge FW (preserving `ZWJ`/`ZWNJ`), E.164 versioned `PHONE_PEPPER` (verify-only retirement). |
| **Engineering & Docs** | 15 | Clean public repo (`README.md`, `ARCHITECTURE.md`, `docs/discovery.md`), contract + concurrency + grey-failure tests, **G1 300-conv harness + synthetic adversarial suite** (matched-dwell `L_max` incl. `W_multiturn`, `RESOLVED → COLLECTING` `23505` race, Takeover with `IN_FLIGHT_AMBIGUOUS` banner, `kek_version` header-tamper GCM failure, email scrubbing, plus all Round 1–8 cases). |
| **Bonus 1: Pincode Serviceability** | +10 | Word-boundary local pre-gate + tenant-scoped `GET /v1/pincodes/{pincode}` keyed on parsed `serviceable` boolean (`true`: 24h TTL, `false`/`404`: 5–15m TTL). |
| **Bonus 2: Tamil & Hindi Script** | +10 | Native Devanagari (`hi`) and Tamil (`ta`) audited templates, SLM extraction, script-aware Tier-0 guards, and voice prompts. |
| **Bonus 3: Outbound Voice Fallback** | +10 | Voice-first ($\Delta P/\Delta c$) `NO_REPLY_REMINDED -> VOICE_IN_PROGRESS` call flow with pre-dial opt-out re-check, interactive multilingual simulator + `PUBLIC_BASE_URL`-verified `X-Twilio-Signature` webhook, Vault-scrubbed transcript logged to timeline. |
