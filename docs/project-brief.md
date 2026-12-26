# Forward Deployed Engineer — Build ✓ Shortlisted

# Congratulations, Rudra. You're in Round 2.

Build your project and submit it by **Sunday, 27 December, 11:59 PM IST**.

## How Round 2 Works

**Solo, 5 days**

21 December, 12 AM to 27 December, 11:59 PM IST. No teams.

**Any stack, any AI tool**

Cursor, Claude Code, Copilot, v0 and more. You must understand every line you ship.

**Step-wise marking**

Every requirement scores on its own. Mandatory items count only if they work on your live link.

**50% project + 50% walkthrough**

We test your live link, then conduct a 20-minute AI walkthrough of your code. Ranked within your level.

---

# Your Problem Statement

**Role:** Forward Deployed Engineer  
**Track:** Build

# Dellivery NDR Rescue: Save Failed Deliveries on WhatsApp

[Download Pilot Pack (Dataset)](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797841775583-dellivery_pack_v1.1.zip)

## 1. Overview

Dellivery ships for 2,000 D2C brands. About 18% of cash-on-delivery orders fail on the first attempt due to reasons such as:

- Customer unreachable
- Wrong address
- "Not ordered"
- Delivery refused

Every failure that turns into a return (RTO) costs the brand ₹150 to ₹200.

Today, the operations team calls customers manually.

You are the Forward Deployed Engineer placed at Dellivery for 5 days. Your job is to understand the workflow, integrate with their systems, and ship an AI agent that:

1. Reaches customers through a WhatsApp-style chat in their language.
2. Understands and fixes the delivery problem.
3. Writes the result back to the transport management system (TMS).

## 2. Expected Architecture

NDR events from the TMS (webhook or polling) → Agent orchestrator → Customer channel (a WhatsApp-style web chat you build; a Telegram bot or Twilio sandbox is also acceptable) → TMS write-back → Operations console.

## 3. What You Get

- A client brief and the transcript of a messy kick-off call.
- A hosted mock TMS API with thin documentation, a limit of 30 requests per minute, random HTTP 500 errors, and pagination.
- 2,000 NDR events.
- 300 sample customer conversations in English, Hindi, Hinglish and Tamil, including some abusive or off-topic conversations.

**Pilot pack:** Client brief, kick-off transcript, 2,000 NDR events and 300 sample conversations.

Extracted locally to [`../pilot/`](../pilot/) (`README.md`, `client_brief.md`, `kickoff_transcript.md`, `ndr_events.jsonl`, `sample_conversations.jsonl`).

[Download the Pilot Pack](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797841775583-dellivery_pack_v1.1.zip)

**TMS Sandbox:** https://d2fx6o52qv8n2b.cloudfront.net

- Documentation: `/`
- Create your own API key using `POST /v1/sandbox/tenants`.

## 4. Test Hooks

Our automated tests use the following endpoints. Keep them exactly as specified and enable them with an environment flag on your deployment.

### 4.1 Start a Conversation

**Endpoint:**

`POST /api/eval/conversations`

**Request:**

```json
{
  "awb": "string",
  "tms_api_key": "string"
}
```

Starts the conversation for that shipment's NDR, reading it from the TMS sandbox using the provided API key.

**Response:**

```json
{
  "conversation_id": "...",
  "messages": [
    {
      "text": "..."
    }
  ]
}
```

### 4.2 Send a Customer Message

**Endpoint:**

`POST /api/eval/conversations/{id}/messages`

**Request:**

```json
{
  "text": "string"
}
```

Delivers one customer message and returns the agent's replies once it has finished acting on it, including any TMS write-back.

**Response:**

```json
{
  "messages": [
    {
      "text": "..."
    }
  ]
}
```

We play customers in English, Hinglish, Hindi and Tamil, then check the TMS.

Our tests run against a TMS that sometimes loses the response to a write that actually succeeded.

> Your GitHub repository must be public and created after the brief unlocks.

---

# 5. Core Requirements

## Mandatory Requirements

### M1. Discovery Note

Create `docs/discovery.md` with a maximum length of 2 pages.

It must cover:

- Users
- Today's process
- Success metrics (RTO rate, re-attempt success)
- Scope and non-scope
- Risks

### M2. TMS Integration

Build a TMS client with:

- Retries and backoff
- Rate limiting
- Pagination
- Idempotent write-backs (no double reschedules)

### M3. Conversation Agent

The agent must:

- Start the right conversation for each failure reason.
- Reply in the customer's language.
- Collect a structured outcome:
  - New delivery slot
  - Corrected address with pincode check
  - Landmark
  - Switch to prepaid
- Confirm the outcome back to the customer.
- Send one reminder if there is no reply.
- Close politely on refusal or abuse.

### M4. Write-back and Timeline

Outcomes must update the TMS with the appropriate status:

- Re-attempt scheduled
- Address updated
- RTO confirmed

Maintain a per-shipment timeline of every event.

### M5. Operations Console

Build an operations console with:

- Live list with filters
- Conversation view
- Human takeover
- Metrics:
  - Contacted
  - Resolved
  - Rescued %
  - Time to resolve

### M6. Safety

- PII must be masked in LLM prompts and logs.
- Never promise refunds or discounts.
- `"STOP"` must opt the customer out.

## Good-to-Have Requirements

### G1. Evaluation Harness

- Evaluate the 300 sample conversations for outcome accuracy.
- Calculate ₹ cost per rescued shipment.

### G2. Per-Brand Configuration

Support configuration for each brand, including:

- Tone
- Allowed actions
- Languages

---

# 6. Bonus Features

- Outbound voice call for customers who do not reply.
- A pincode serviceability check.
- Replies in Tamil or Hindi script.

---

# 7. Evaluation Checklist

| Area | What We Look For | Points |
|---|---|---:|
| Discovery and scoping | Realistic scope, measurable metrics | 10 |
| TMS integration | Retries, limits, pagination, idempotency under failures | 15 |
| Conversation agent | Right outcome, multilingual support, edge cases (hidden conversations) | 20 |
| Write-back | Correct, idempotent, full timeline | 15 |
| Operations console | Usable, human takeover, metrics | 15 |
| Safety | PII masking, no false promises, opt-out | 10 |
| Engineering | Deployment, documentation, tests | 15 |
| Bonus | Any bonus feature, working live | +30 |
| **Total** | | **100 + 30 bonus** |

## 8. Walkthrough Expectations

The walkthrough will ask about:

1. A role-play explaining a wrong reschedule to the Dellivery operations head.
2. Your scoping trade-offs.
3. What you would measure in week 1 of a real rollout.

---

# 9. Submit Your Project

**Deadline:** Sunday, 27 December, 11:59 PM IST.

Links lock once you submit.

## Submission Fields

### 1. GitHub Repository Link *

Your repository must be public and created after 21 December, 12 AM.

### 2. Live Link to Your Working Solution *

Your solution must work without you and remain live until 31 January.

### 3. What You Built, in 3 Lines *

The AI interview starts from this description.

**Character limit:** 600 characters.

### 4. Confirmation

- [ ] My repo is public and has a `README.md` and `ARCHITECTURE.md`.
- [ ] I built this myself and understand every line.
