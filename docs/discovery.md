# Dellivery NDR Rescue Pilot — Discovery Note

## 1. Context & Problem
About 18% of COD shipments fail on the first attempt. Dellivery's 40-person Gurugram desk calls customers from a spreadsheet and reaches ~35% before RTO, costing brands **INR 150–200** per return. The pilot target (4 weeks) is:
- RTO rate down from **31% → < 24%**
- Re-attempt success **> 70%**
- Median time to resolve **< 2 hours**
- Cost per rescued shipment **≤ ₹10**

## 2. Key Findings from Data & Live TMS Sandbox
- **Dataset shape (`ndr_events.jsonl`, 2,000 events):** All COD, 10 brands, 10 cities (`attempt_no` 1 = 985, 2 = 1,015). Failure reasons: `CUSTOMER_NOT_REACHABLE` (757), `ADDRESS_ISSUE` (462), `FUTURE_DELIVERY_REQUESTED` (270), `CUSTOMER_REFUSED` (266), `COD_NOT_READY` (245).
- **Hinglish gap:** `preferred_language` only contains `hi` (675), `en` (452), `ta` (260), and `null` (613) — **no `hinglish`**, yet 88/300 (29%) of customer replies are Hinglish. Outreach uses `preferred_language` (defaulting to English for `null`), then mirrors the customer's actual language and script on every reply.
- **Live TMS contract surprises:**
  - `GET /v1/shipments/{awb}` omits `customer` and `courier_remark`, so ingestion fetches `GET /v1/ndr?awb={awb}` first and `/v1/shipments/{awb}` for `opted_out`/status.
  - `GET /v1/pincodes/{pincode}` flakes with real `500` timeouts and returns HTTP `200` with `{"valid": bool, "serviceable": bool}` (no `city`), so `city` is carried from the NDR/shipment.
  - `POST /v1/shipments/{awb}/reattempt` returns HTTP `422` (`SUNDAY`) on Sundays.
  - `POST /v1/shipments/{awb}/payment-mode` returns `payment_link`, which is sent back to the customer after confirmation.
- **STOP vs abuse disambiguation:** `"You people are useless idiots, stop wasting my time"` is angry abuse (`close_politely`, no write-back), not opt-out. Naive `"stop" in text` matching causes false opt-outs.
- **Address retry UX:** All 11 invalid pincode eval samples are 5-digit typos (`40002`, `11001`, etc.). Validating 6-digit format locally saves TMS rate-limit quota and keeps `line1`/`landmark` in a draft so the customer only has to correct the pincode.
- **CUSTOMER_REFUSED 2-turn pattern:** Customers saying *"I never ordered this"* often confirm immediately on turn 2. Asking briefly whether someone at home ordered *inside* the RTO confirmation turn respects ops guidance without stalling turn 2.

## 3. Privacy, Safety & Cost Trade-offs
- **PII masking vs address extraction:** Stored customer `name`, `phone`, and original `address.line1` are encrypted at rest (Fernet) and replaced with placeholders before LLM calls; logs redact phone numbers, emails, and bearer tokens globally. Inbound new addresses cannot be parsed without seeing the text; we redact embedded phone/email patterns and avoid logging raw addresses or prompts.
- **Hybrid guardrails:** Deterministic fast-paths handle `STOP` (immediate opt-out, zero confirmation delay), prompt injection, abuse, discount/refund requests, exact confirmations, 6-digit pincode checks, and IST/no-Sunday validation. This eliminates LLM hallucination on legal/brand rules and cuts free-tier LLM usage by ~50%.
- **Estimated cost per rescue (≤ ₹10 target):** On Gemini free tier actual spend is ₹0. To give finance a realistic production figure, every outbound message records estimated unit cost (`ESTIMATED_MESSAGE_COST_INR=₹0.80` WhatsApp assumption + token cost using Gemini Flash-tier rates). A typical 2–3 outbound message rescue lands around **₹2.50–₹4.00**, well under the ₹10 ceiling.

## 4. Risks & 4-Week Pilot Rollout
- **Single-process limiter:** The `28/min` per-key limiter lives in memory, so production runs `--workers 1`. Before scaling horizontally, move the sliding window to Redis.
- **Free-tier sleep:** Render free web services sleep after 15 idle minutes (pausing background polling/reminders); upgrade to an always-on instance for live production traffic.
- **Unverified edge cases:** Max courier attempt cap (attempt 3+) and live webhook signing header format should be confirmed with Karan before scaling beyond pilot brands.
- **Rollout plan:** Week 1 shadow mode (10% of 2 pilot brands, desk reviews all proposals) → Week 2 live automated re-attempt + prepaid with desk takeover → Week 3 add address updates + Tamil/Hindi QA sampling → Week 4 expand to all 10 brands if RTO < 24%, re-attempt success > 70%, and median TTR < 2h.
