# Discovery Note — Dellivery NDR Rescue Pilot

**Author:** Rudra (Forward Deployed Engineer) · **Client:** Ritu Malhotra, Head of Last-Mile Operations, Dellivery  
**Scope:** 5-day pilot build (COD NDR rescue on WhatsApp-style chat)

---

## 1. Users & Stakeholders

| User | Core Job-to-be-Done | Primary Pain Point Today |
| :--- | :--- | :--- |
| **COD Customer** (EN / HI / Hinglish / TA) | Fix a failed delivery (slot, address, online payment) or decline cleanly in their own language | Missed calls from unknown numbers; confusing follow-ups; no self-serve chat option |
| **NDR Desk Agent** (40-person Gurugram team) | Rescue reachable NDRs and handle angry/complex escalations | Calling sequentially from a spreadsheet; only **35% reach**, often after RTO cutoff |
| **Head of Ops (Ritu)** | Cut RTO rate across 2,000 D2C brands without exceeding **₹10/rescue** | Blind to live rescue funnel, turnaround time, and unit cost per rescued shipment |
| **Legal & Brand Partners** | Protect customer PII and prevent unauthorized refund/discount promises | Risk of PII leaking into third-party AI logs; rogue discounts billed back to Dellivery |

---

## 2. Today's Process & Baseline Economics

1. **18% of COD orders fail on first attempt** (2,000 seeded NDRs in pilot sandbox):
   - `CUSTOMER_NOT_REACHABLE` (37.9%, 757)
   - `ADDRESS_ISSUE` (23.1%, 462)
   - `FUTURE_DELIVERY_REQUESTED` (13.5%, 270)
   - `CUSTOMER_REFUSED` (13.3%, 266)
   - `COD_NOT_READY` (12.2%, 245)
2. **Manual Desk Workflow:** Ops calls sequentially from a spreadsheet → reaches **~35%** after couriers have already queued shipments for return. **50.8% (1,015/2,000)** are already on `attempt_no = 2` (imminent RTO). Average COD value is **₹926** (range ₹199–₹1,649), and **30.7% (613/2,000)** lack `preferred_language`.
3. **Cost of Inaction:** Each RTO costs **₹150–₹200** in two-way freight; brands are churning over **31%** RTO rates.
4. **Legacy TMS Constraints:** Paginated feed (`50/page`, 40 pages), **30 RPM/key** hard cap, random `5xx` errors, unreliable webhooks, and **response-loss-after-commit** write failures that cause double-booked courier runs without `Idempotency-Key`.

---

## 3. Success Metrics (4-Week Pilot Targets)

| Metric | Current Baseline | 4-Week Pilot Target | Guardrail / Instrumentation |
| :--- | :---: | :---: | :--- |
| **RTO Rate (pilot brands)** | 31% | **< 24%** | Daily brand-level cohort delta vs. holdout |
| **Re-attempt Success Rate** | Manual baseline | **> 70%** | First-run delivered scans post-write-back |
| **Median Time to Resolve** | Hours / post-cutoff | **< 2 hours** | Right-censored TTR + open-age p90 in Ops Console |
| **Unit Cost / Delivered Rescue** | Manual desk labor | **≤ ₹10.00** | Tracked live as `(LLM + WhatsApp + Voice + Ops) / delivered_rescues` |
| **Double-Bookings / Duplicate Writes** | Occasional vendor retries | **0** | Pre-persisted UUID `Idempotency-Key` + outbox audit |
| **Safety & Compliance** | Manual policing | **0 PII leaks · 0 promises · 0 post-STOP sends** | Automated Layer-3 leak gate + Tier-2 Policy Firewall |

---

## 4. Scope vs. Non-Scope (Pilot Cut Line)

### In Scope
- **Resilient TMS Gateway:** Per-tenant 30 RPM rate limiting, retries/backoff, pagination, pincode serviceability check (`200 {"serviceable": true/false}` caching), and write-ahead idempotent write-backs (`reattempt`, `address`, `payment-mode`, `rto`, `opt-out`).
- **Multilingual AI Agent:** English, Hindi (Devanagari), Hinglish, and Tamil (Tamil script) supporting all 5 NDR reason codes, slot/IST calendar checks (`today..+3`, never Sunday), address + pincode validation, prepaid link trigger, 1-reminder cap, polite close on abuse, and instant `STOP` opt-out.
- **Safety Stack:** 3-Layer PII Vault (zero phone/email/address in external LLM prompts or logs), audited immutable templates, and read-only NFKC/homoglyph-folded policy firewall.
- **Operations Console & Bonus:** Filterable live list, conversation view, 1-click Human Takeover/Release (`control_epoch` fence), KPIs + ₹/delivered-rescue telemetry, redacted PII Audit Drawer, G2 per-brand config, G1 300-conv eval harness, and no-reply outbound voice fallback.

### Out of Scope (Non-Scope for 5-Day Pilot)
- Live Meta WhatsApp Business API template approval & billing setup (represented by WhatsApp-style web chat).
- Direct UPI/PG checkout hosting (TMS owns sending the official prepaid payment link).
- Automated refunds, discounts, or brand-billed concessions (explicitly forbidden).
- Multi-region active-active TMS proxy / Kubernetes deployment (single-worker Postgres-backed service meets pilot throughput cleanly).

---

## 5. Key Risks & Mitigations

| Risk | Severity | Mitigation Built Into Pilot |
| :--- | :---: | :--- |
| **Double-booked re-attempt on lost response** | High | Write-ahead outbox persists UUID `Idempotency-Key` *before* HTTP send; retries reuse exact key; `shipment_state` unique constraints dedupe repeats. |
| **PII leaked into third-party LLM / logs** | High | 3-Layer PII Vault redacts phones (mobile/STD/toll-free/Unicode), emails, names, and addresses before LLM calls; Layer-3 aborts on leak; structured log filter scrubs HTTP bodies. |
| **Unauthorized discount / refund promise** | High | Transactional intents use pre-audited immutable templates; free-form replies pass NFKC/homoglyph-folded hedge-aware Policy Firewall. |
| **Post-`STOP` contact** | High | Absorbing `opt_out_seq` cancels all pending/in-flight writes; global `(tenant_id, E.164 blind index)` suppression blocks future AWBs; pre-dial voice check blocks calls. |
| **Cost > ₹10/delivered rescue** | Medium | Tier-0 deterministic FSM deflects `STOP`, confirmations, invalid pincodes, and IST dates at ₹0; voice-first (`ΔP/Δc`) handles `no_reply` before ₹18 human ops. |
| **Invalid / Sunday re-attempt dates** | Medium | Frozen IST `YYYY-MM-DD` solver shifts Sundays automatically inside Turn 1's confirmation prompt and re-validates on commit (surviving midnight rollover). |
