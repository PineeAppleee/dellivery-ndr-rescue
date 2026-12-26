# NDR Rescue Agent: architecture and build spec

## Goal
When a cash-on-delivery attempt fails, contact the customer on chat in their language, fix the problem, and write the result back to the TMS.

## Tech stack
| Layer | Choice |
|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, routes under `/v1` except the fixed test hooks and webhook |
| Database | PostgreSQL, SQLAlchemy 2, Alembic migrations |
| Jobs and rate limiting | Postgres job table (`FOR UPDATE SKIP LOCKED`), worker and scheduler inside the single API process, in-memory limiter per key |
| TMS and LLM calls | httpx, tenacity (backoff with jitter), timeouts, structured LLM output validated by Pydantic |
| Frontend | Next.js, TypeScript, Tailwind CSS |
| Auth | Console login with hashed passwords and HTTP-only session cookie; secret token on the webhook |
| Observability | JSON logs with request IDs, OpenTelemetry, Sentry, `/health` and `/ready` |
| Quality | pytest, Testcontainers, Playwright, Ruff, mypy, ESLint |
| Delivery | Docker Compose locally, GitHub Actions CI, free hosting (below) |

## Flow
```mermaid
flowchart LR
  T[Mock TMS] -->|webhook / polling| I[Ingest]
  I --> A[Agent orchestrator]
  A <--> L[LLM]
  I --> Q[Postgres job queue]
  Q --> A
  A <--> C[Customer chat]
  A --> V[Validator]
  V -->|idempotent write| T
  A --> D[(PostgreSQL)]
  D <--> O[Ops console]
```
1. An NDR arrives by webhook or polling. Skip duplicates and opted-out customers.
2. Fetch the shipment and open a conversation based on the failure reason.
3. The customer replies. The LLM returns structured JSON: language, intent, proposed action, reply.
4. The agent repeats the details and waits for a clear yes.
5. Code validates the action, then writes to the TMS. Success is reported only after the write succeeds.
6. Every step goes on the shipment timeline.

## Free services
| Need | Service | Watch out for |
|---|---|---|
| API and worker | Render free web service | Sleeps after 15 idle minutes; restarts at any time; keep all state in Postgres |
| Database | Neon free Postgres (1 GB per project) | Pauses when idle and resumes on the next query |
| Frontend | Vercel Hobby | Personal, non-commercial use only; proxy API calls through Next.js |
| LLM | Gemini API free tier | Low per-project rate limits; prompts may be used by Google, so send masked test data only |
| CI | GitHub Actions on the public repo | |

Keep the LLM behind one interface so the provider can change. Limit its requests too, back off on 429, and check your actual quota in Google AI Studio. Sentry and OpenTelemetry are optional.

## Repository layout
```
backend/app/{api,domain,services,integrations,db,workers}
backend/tests/{unit,integration,eval}
frontend/
docs/   docker-compose.yml   .github/workflows/ci.yml   .env.example
```
Business rules live in `domain` and do not import FastAPI, the database or the LLM client.

## Data model
`tenants` (encrypted TMS API key + SHA-256 lookup hash), `brands`, `users`, `shipments` (encrypted name/phone/line1 + phone hash), `conversations`, `messages` (includes `prompt_tokens`, `completion_tokens`, `estimated_cost_inr`), `outcomes` (unique per `conversation_id` + `action_type`), `tms_writes` (idempotency key derived from `outcome_id`, payload, status, attempts), `timeline_events` (append-only), `opt_outs` (unique per `tenant_id` + `phone_hash`), `jobs` (`FOR UPDATE SKIP LOCKED`). Unique constraints: one conversation per tenant, AWB and NDR event; one row per idempotency key.

## Key trade-offs
- **Single-process rate limiter & worker (`--workers 1`):** Keeps free-tier deployment simple (one Render service, no Redis). Trade-off: cannot scale horizontally beyond one instance without moving the sliding window to Redis.
- **Render free tier sleep:** Pauses background polling/reminders after 15 idle minutes until woken; acceptable for pilot/demo, upgrade to always-on for live SLAs.
- **Hybrid deterministic guardrails + `LLMProvider` interface:** Enforcing `STOP`, prompt injection, abuse, discount/refund refusal, Sunday/IST dates, 6-digit pincodes, and explicit confirmation in code guarantees safety and zero hallucinations while reducing LLM spend. Trade-off: the offline `HeuristicProvider` only handles structured phrasing; enable `GEMINI_API_KEY` for unconstrained customer replies.
- **PII masking vs free-form new addresses:** Stored names, phones, and original addresses are encrypted at rest and replaced with placeholders before LLM calls; logs redact phones/emails/tokens globally. Inbound new addresses cannot be parsed without reading the text, so embedded phone/email patterns are redacted and raw addresses are never logged.
- **Same-origin Next.js proxy:** Rewriting `/v1/*` and `/health` through `next.config.mjs` keeps `HttpOnly; SameSite=Lax` cookies working across Vercel and Render without fragile cross-site cookie flags.
- **`outcomes` unique on `(conversation_id, action_type)`:** Prevents duplicate writes for the same action while still letting a subsequent `STOP` opt-out write proceed even if an earlier `reattempt` write stayed unresolved.
- **Scope cuts for 2 days:** Deferred OpenTelemetry, Sentry, and Playwright E2E in favor of structured JSON logs, real `postgres:16-alpine` CI, live TMS sandbox verification, and 23 automated unit/integration tests.

## Reliability standards
- Save the intended write in `tms_writes` before calling the TMS, then retry with the same key until the result is known. Derive the key from the confirmed outcome ID.
- A worker picks up pending writes after a crash.
- Lock each conversation while processing a message.
- Limit TMS calls to 28/minute per API key and obey `Retry-After`. Priority: customer writes, live chats, then polling. Run exactly one API instance; move the limiter to Redis before adding more.
- Test hooks run the work inline and reply only after the write finishes.
- If a write stays unresolved, hand over to a human and say nothing is confirmed.

## Security and privacy standards
- Secrets come from environment variables, never the repo. Encrypt test-tenant API keys at rest.
- Mask PII in logs, traces, error reports and LLM prompts. Replace names and phones with placeholders.
- Validate all input, limit request sizes, rate-limit the chat, use unguessable chat links.
- Brand-scoped data access and role checks (agent, admin).
- Define a data retention period.

## Conversation states
`open → awaiting_confirmation → writing → rescued | rto`. Any open state can move to `opted_out`, `closed_abuse` or `human`. Send one reminder if there is no reply.

## TMS API
Base: `https://d2fx6o52qv8n2b.cloudfront.net` (docs at `/`). Auth: `Authorization: Bearer <key>`.

| Call | Body |
|---|---|
| `POST /v1/sandbox/tenants` | `{"name"}` |
| `GET /v1/ndr?status=open&page=1&per_page=50` | also `?awb=`; `next_page` is null at the end |
| `GET /v1/shipments/{awb}` | status and timeline |
| `POST /v1/shipments/{awb}/reattempt` | `{"date","slot":"morning\|afternoon\|evening","note"}` |
| `POST /v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` |
| `POST /v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` |
| `POST /v1/shipments/{awb}/rto` | `{"reason"}` |
| `POST /v1/shipments/{awb}/opt-out` | `{}` |
| `GET /v1/pincodes/{pincode}` | serviceability |
| `POST /v1/webhooks` | `{"url"}` |
| `POST /v1/sandbox/ndr` | `{"reason_code","language","customer_name"}` |

Writes accept `Idempotency-Key`. Re-attempt dates run from today to 3 days ahead (IST), never Sunday.

## Test hooks (keep exact; enable by env flag)
- `POST /api/eval/conversations` with `{"awb","tms_api_key"}` returns `{"conversation_id","messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` returns `{"messages":[{"text"}]}` after any TMS write has finished

## Rules that must hold
- A lost response to a successful write must not cause a second reschedule.
- No write without customer confirmation.
- Mask PII in LLM prompts and logs.
- Never promise refunds or discounts.
- STOP opts the customer out.

## Console
Live list with filters, conversation view, timeline, take over and release, and metrics: contacted, resolved, rescued %, time to resolve, cost per rescue. Per-brand tone, allowed actions and languages.

## Definition of done
- CI passes lint, type checks and tests on every push.
- Tests cover 429, 500, lost write response, duplicate webhook, bad date, bad pincode, STOP and prompt injection.
- Eval reports outcome accuracy per language on the 300 samples.
- The deployed test hooks pass against the sandbox.

## Deliverables
Public GitHub repo (created after the brief unlocks), live link, `docs/discovery.md` (max 2 pages), README, ADRs for major choices.

## Antigravity prompts (run in order; review and commit after each)
1. "Read ARCHITECTURE.md and the pilot pack. List mismatches and open questions, then plan. No code yet."
2. "Scaffold the repo, Docker Compose, CI, models and migrations."
3. "Build the TMS client with a shared rate limiter and the durable write flow, with failure tests."
4. "Build the agent, safety rules, test hooks and workers, with tests."
5. "Build the console and customer chat with authentication."
6. "Deploy, then run the test hooks against the live link."
7. "Add the eval, per-brand config and observability."
8. "Review for idempotency, race conditions, PII leaks and missing tests. Fix what you find."

## Two-day priority
**Day 1:** prompts 1–4, plus a first deploy. **Day 2:** prompts 5–8, discovery note and demo rehearsal.
If time runs short, cut OpenTelemetry, Playwright, per-brand config and ADRs first. Never cut idempotency, confirmation, masking, opt-out or the test hooks.
