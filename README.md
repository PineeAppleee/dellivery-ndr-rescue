# Dellivery NDR Rescue Agent

Automated COD Non-Delivery Report (NDR) rescue agent and operations console built for the Dellivery pilot.

When a Cash-on-Delivery attempt fails, the system ingests the NDR (webhook + polling), contacts the customer in **English, Hindi, Hinglish, or Tamil**, resolves the issue (re-attempt slot, address update, prepaid switch, or RTO), enforces legal/brand guardrails, and writes the confirmed outcome back to the TMS idempotently.

## Architecture
- **Backend (`backend/`)**: Python 3.11+/3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (`FOR UPDATE SKIP LOCKED` job queue), httpx + per-key priority rate limiter (`28/min`, `WRITE > CHAT > POLL`).
- **Pure domain layer (`backend/app/domain/`)**: Zero FastAPI, SQLAlchemy, HTTP, or LLM imports. Holds state transitions, IST/no-Sunday date validation, 6-digit pincode checks, PII masking, `STOP` vs abuse disambiguation, and discount/refund promise guardrails.
- **Durable TMS writes (`backend/app/services/tms_writes.py`)**: Persists `outcomes` + `tms_writes` *before* calling the TMS, derives `Idempotency-Key` from the outcome ID, retries 429/5xx/timeouts with the same key, recovers stale `in_flight` writes, and hands unresolved writes to human ops ("nothing is confirmed yet").
- **LLM abstraction (`backend/app/integrations/llm.py`)**: Single `LLMProvider` protocol supporting Gemini free tier (`LLM_PROVIDER=gemini` with `GEMINI_API_KEY`) and a deterministic multilingual `HeuristicProvider` (`LLM_PROVIDER=heuristic`) for CI, offline tests, and zero-key development.
- **Frontend (`frontend/`)**: Next.js 15, TypeScript, Tailwind CSS. Same-origin `/v1/*` proxy keeps HTTP-only session cookies working cleanly across Vercel + Render.
  - `/` — Ops console (auth gate, KPI strip incl. estimated cost/rescue vs ₹10 target, filters, 5s auto-refresh)
  - `/conversations/[id]` — Transcript, shipment summary, Take Over / Release, manual reply, idempotent TMS writes, append-only timeline
  - `/brands` — Per-brand tone, allowed actions, and languages (admin editable, agent read-only)
  - `/chat/[token]` — Mobile-first customer chat via unguessable token

## Exact Test Hooks (enabled via `ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations` with `{"awb","tms_api_key"}` → `{"conversation_id","messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` → `{"messages":[{"text"}]}` (returns synchronously after any TMS write finishes)

## Local Setup (Docker Compose)
```bash
cp .env.example .env
# Generate ENCRYPTION_KEY:
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build
```
- Backend API: `http://localhost:8000` (`/health`, `/ready`, `/docs`)
- Frontend:
```bash
cd frontend && npm install && npm run dev
```
Open `http://localhost:3000`. Seeded credentials come from `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` and `SEED_AGENT_EMAIL` / `SEED_AGENT_PASSWORD` in `.env`.

## Running Checks & Eval Locally
```bash
cd backend
.venv/bin/ruff check app tests eval_runner.py
.venv/bin/ruff format --check app tests eval_runner.py
.venv/bin/mypy app
.venv/bin/pytest -v
.venv/bin/python eval_runner.py heuristic 300 2026-12-23
# With a free Gemini API key in .env:
.venv/bin/python eval_runner.py gemini 50 2026-12-23
```
```bash
cd frontend
npm run lint && npm run typecheck && npm run build
```

## Free-Tier Deployment
1. **Database — Neon free Postgres**: Create a project, copy `DATABASE_URL` (`postgresql+psycopg://...`).
2. **API + worker — Render free web service**:
   - Root directory: `backend`, build via `Dockerfile` (`--workers 1` is mandatory for the single-process 28/min limiter).
   - Required env vars: `APP_ENV=production`, `DATABASE_URL`, `ENCRYPTION_KEY`, `SESSION_SECRET`, `WEBHOOK_SECRET`, `ENABLE_EVAL_HOOKS=true`, `CORS_ORIGINS=https://<your-vercel-app>`, `LLM_PROVIDER` (`gemini` + `GEMINI_API_KEY`, or `heuristic`), `SEED_ADMIN_*`, `SEED_AGENT_*`.
   - Note: Render free tier sleeps after 15 idle minutes (which pauses polling/reminders until the next request).
3. **Frontend — Vercel Hobby**: Root directory `frontend`, env var `BACKEND_URL=https://<your-render-app>.onrender.com`.

## Test Logins
Console users are seeded on startup from environment variables (never hardcoded or committed):
- **Admin** (`SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`, default email `admin@dellivery.example`) — full console access + editable `/brands` config.
- **Agent** (`SEED_AGENT_EMAIL` / `SEED_AGENT_PASSWORD`, default email `agent@dellivery.example`) — console, takeover, manual reply, read-only `/brands`.
- **Reviewer note:** supply passwords via `.env` locally or your Render dashboard; share demo credentials privately in the submission form rather than committing them here.

## Feature Status
| Area | Status | Notes |
|---|---|---|
| Idempotent TMS writes (`tms_writes` + `Idempotency-Key`) | Done | Verified with timeout/429/500/crash-recovery tests and live sandbox writes |
| Rate limiter (`28/min`, `WRITE > CHAT > POLL`) & `Retry-After` | Done | Single-process in-memory (`--workers 1`) |
| Multilingual agent (`en`, `hinglish`, `hi`, `ta`) | Done | Deterministic guardrails + `GeminiProvider` + `HeuristicProvider` |
| Confirmation gate, Sunday/IST date check, 6-digit pincode check | Done | Verified live (`2026-12-27` Sunday rejected; `2026-12-26` scheduled) |
| `STOP` opt-out (immediate + cross-AWB suppression) & abuse close | Done | Disambiguates `STOP` vs `"stop wasting my time"` |
| No-discount/refund promise guardrail & prompt-injection guard | Done | Input fast-path + post-LLM reply filter |
| Exact eval hooks (`/api/eval/conversations`, `/{id}/messages`) | Done | Tested locally against live TMS sandbox |
| Ops console, brand config, customer `/chat/[token]` | Done | Next.js 15 + Tailwind, same-origin proxy |
| 1-reminder → human handover & optional NDR poller | Done | Tested with fake clock; `ENABLE_POLLER` defaults to `false` |
| Bulk 2,000 NDR ingest & dedup test | Done | 2,000 created, 0 errors, 2,000 deduped, 0 PII leaks |
| CI on real `postgres:16-alpine` + frontend build | Done | GitHub Actions passing (`ruff`, `mypy`, `alembic`, 23 `pytest`, Next.js build) |
| 300-sample eval (offline `HeuristicProvider`) | Done | 300/300 (100.0%) on weekday `2026-12-23` |
| 300-sample eval (live `GeminiProvider`) | Pending | Requires setting a free `GEMINI_API_KEY` |
| OpenTelemetry, Sentry, Playwright E2E | Deferred | Cut intentionally to protect core 2-day scope |

## AI Usage Log
| Tool | Used for | Human verification |
|---|---|---|
| Antigravity (Gemini) | Reviewing `ARCHITECTURE.md` vs pilot pack, scaffolding FastAPI + Next.js code, writing unit/integration tests, QA audit, docs, and CI debugging | Verified live TMS sandbox schemas via API probes; ran `ruff`, `mypy`, 23 `pytest` tests on real Postgres 16 in CI, bulk 2,000-row ingest check, 300-sample eval, and frontend lint/typecheck/build. |
| Gemini API (runtime, optional) | Structured intent/slot/address extraction when `LLM_PROVIDER=gemini` | Behind Pydantic validation, PII masking, and deterministic safety/promise guardrails. |

## Docs
- [Discovery Note](docs/discovery.md)
- [Architecture Decision Records](docs/adrs.md)
- [Architecture Spec](ARCHITECTURE.md)
