# Architecture — Dellivery NDR Rescue

This system treats Dellivery's COD NDR rescue problem as **Online Stochastic Multi-Tenant Scheduling & Min-Cost Control Under Grey Failures**, implemented as three coupled lightweight engines inside a single deployable FastAPI + React service.

## System Diagram

```mermaid
flowchart LR
    TMS["Mock TMS API<br/>(30 RPM/key, 5xx, Lost Responses)"]

    subgraph GW["Engine A: Multi-Tenant TMS Gateway (--workers 1)"]
        L0["Lane 0: Interactive Sync<br/>(3-Table Lock + Inline Retry + epoch)"]
        L1["Lane 1: Async Recovery Outbox<br/>(SKIP LOCKED + Fenced DLQ + opt-out)"]
        L2["Lane 2: 2-Sweep Recon + Probe +<br/>Matched-Dwell WIP + ROI Score"]
        TB["Per-Tenant Token Bucket (tenant_id)<br/>+ Split p_5xx/p_429 + Payload Pin Cache"]
        L0 --> TB
        L1 --> TB
        L2 --> TB
    end

    subgraph CORE["Engines B & C: Orchestrator"]
        VAULT["v<n> AES-GCM (IV+AAD) 3-Layer Vault<br/>(Len-Preserving + Phone/Email Scrub)"]
        FSM["Tier-0 Deterministic FSM<br/>(STOP, Confirm/Reject, Strict Pin, IST)"]
        SLM["Tier-1 Fast SLM (Gemini Flash)<br/>(Structured JSON + Audited Templates)"]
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
        CHAT["WhatsApp Web Chat"]
        VOICE["Bonus: Voice-First Fallback<br/>(PUBLIC_BASE_URL Twilio HMAC + STT Vault)"]
        EVAL["Eval Hooks (ENABLE_EVAL_HOOKS)<br/>UUIDv4 + NAT-Safe IP/Tenant Caps"]
        OPS["Ops Console (Auth + Plain-Text + CSP)<br/>HUMAN_ACTIVE + Timeline + Audit"]
    end

    TMS <--> TB
    TB <--> CORE
    CORE_OUT <--> CHAT
    CORE_OUT <--> VOICE
    CORE_OUT <--> EVAL
    CORE_OUT <--> OPS
```

## Core Engines

### Engine A — Multi-Tenant TMS Gateway (`backend/app/tms/`)
- **Immutable `tenant_id` & Versioned Secrets (`crypto.py`):** Every `tms_api_key` maps via `tenant_key_aliases(v<n>:<HMAC-SHA256>)` to an immutable UUID `tenant_id`. All DB uniques, caches, opt-out blind indexes, and AES-GCM `AAD` (`kek_version` authenticated inside `AAD`) key on `tenant_id`.
- **3-Lane Preemptive Token Bucket (`rate_limiter.py`):** Per-tenant rolling 30 RPM limiter (`time.monotonic()`, burst=1, `--workers 1` single-process enforcement), split `p_5xx`/`p_429`/`401` EWMAs, AIMD brownout throttling, and gated 30s half-open probes.
- **Write-Ahead Idempotent Outbox (`outbox.py`):** Strict 3-table lock order (`shipment_state → conversation → outbox_intent`), short DB transactions releasing locks before HTTP calls, generated UUID `Idempotency-Key` persisted pre-send, payload-hash dedupe (excluding volatile `note`), inline Lane-0 retries within wall-clock `inline_deadline_ms`, wire-time `opt_out_seq` & `control_epoch` checks, authoritative re-`SELECT` after `0-row` CAS, absorbing `CANCELLED_BY_OPTOUT` gate, and compliance-safe `DLQ`.
- **Matched-Dwell Pacer & ROI Scorer (`scheduler.py`):** Separates restart-safe 2-sweep `GET /v1/ndr` reconciliation (`K=10` capped confirm GETs inside `λ_bg`) from outreach pacing bounded by `L_max = max(L_floor, λ_out · [W_censored + (1 - p_noreply)·W_multiturn])` and a dimensionless retry-aware ROI score with 1-in-10 active-set anti-starvation.
- **Payload-Aware Pincode Cache:** Keyed by `(tenant_id, pincode)`, TTL driven by parsed `serviceable` boolean (`true`: 24h, `false`/`404`: 10m; never caches `5xx`/`429`).

### Engine B — 3-Tier Cascaded Dialogue FSM (`backend/app/agent/`)
- **States:** `INIT → COLLECTING → AWAITING_CONFIRMATION → WRITING_TMS → RESOLVED` (re-enters `COLLECTING` only for open non-RTO shipments) `| OPTED_OUT | NO_REPLY_REMINDED → VOICE_IN_PROGRESS → ESCALATED_OPS | HUMAN_ACTIVE`.
- **Tier 0 (`₹0`, `<2ms`):** Normalized clause-aware `STOP` detector (with negation checks), strict anchored confirm/reject guards, draft-preserving + progressive slot-merge pincode parser (`(?<!\d)[1-9]\d{2} ?\d{3}(?!\d)`), frozen-IST Sunday-shift calendar solver (`offset=3`→Saturday, midnight `offset<0` revert-to-confirm), and eval-safe 1-reminder timer.
- **Tier 1:** Fast multilingual SLM (`Gemini 2.5 Flash` / `OpenRouter` / deterministic heuristic fallback) running strictly on `llm_safe_text` with structured JSON output and pre-audited immutable templates for transactional intents.
- **Tier 2:** Bypasses immutable template IDs; blocks echoed `⟦V` tokens and phone/email patterns; uses a separate read-only NFKC/`Cf`-strip/confusable-folded buffer (preserving valid Devanagari/Tamil `ZWJ`/`ZWNJ`) to enforce zero-promise compliance across EN/HI/Hinglish/TA.

### Engine C — 3-Layer Reversible PII Vault (`backend/app/pii/vault.py`)
- **Dual-Projection History:** `rendered_text` (customer/authenticated Ops) vs. `llm_safe_text` (nonce-tokenized/masked history for LLM).
- **Length-Preserving Mapping & Raw-First Extraction:** Uses per-codepoint `unicodedata.digit()` (zero index shift), extracts `line1`/`landmark`/`pincode` raw-first (scrubbing embedded phones/emails), detects balanced-paren mobiles, STD landlines, `1800`/`1860` toll-free numbers, and emails, applies Layer-1 word-boundary (`len ≥ 4`) + Indic transliteration (`len ≥ 5`, `Levenshtein ≤ 1`) scrubbing, and enforces Layer-3 abort-on-leak.
- **Persistence:** Encrypted at rest with `v<n>:` AES-256-GCM (fresh 96-bit IV + `AAD` containing `kek_version`).

## Key Scoping Trade-Offs

| Component | OSS Alternative | Why Lightweight Bespoke Fits Here | Production Migration Path |
| :--- | :--- | :--- | :--- |
| Write-Ahead Outbox | Temporal / Celery | Zero multi-container fragility; identical effectively-once guarantees on Postgres | Temporal / SQS workers |
| 3-Lane Token Bucket | Envoy / Resilience4j | Dynamic per-request `tms_api_key` isolation in ~80 LOC | Redis Lua token buckets |
| 3-Layer Hybrid PII Vault | Microsoft Presidio | Strong Hinglish/Tamil Indian address + phone coverage at `<2ms`, `0 MB` ML footprint | GPU Indic-NER inside Layer 2 |
| Template + Policy Firewall | NeMo Guardrails | ₹0 cost and `<1ms` latency protecting the ₹10/rescue cap | Async 5% offline LLM-judge audit |
| Tier-0/1 FSM Cascade | RouteLLM / FrugalGPT | Zero router overhead on deterministic FSM states | Keep FSM fast-paths; dynamic Tier-1 routing |
