# Architecture Decision Records (ADRs)

## ADR-001: Durable `tms_writes` Outbox + Deterministic `Idempotency-Key`
- **Decision:** Persist `outcomes` and `tms_writes` (`status=pending`) in Postgres *before* calling the TMS. Derive `Idempotency-Key` as `ndr-{outcome.id}` and retry 429/5xx/timeouts with the exact same key.
- **Why:** A lost response after a successful write must never double-schedule a courier run. `outcomes` is unique per `(conversation_id, action_type)` so an unresolved `reattempt` never blocks a subsequent `opt_out` write.
- **Trade-off:** Adds one DB commit before every TMS mutation; trivial latency compared to preventing courier penalties.

## ADR-002: Single-Process Worker & Priority Rate Limiter (`--workers 1`)
- **Decision:** Run recovery, reminder, and optional polling loops inside FastAPI's lifespan with an in-memory per-key sliding-window limiter (`28/min`, `WRITE > CHAT > POLL`).
- **Why:** Fits free-tier hosting (one Render web service) with zero Redis cost, while keeping a safety margin below TMS's `30/min` cap.
- **Trade-off:** Cannot horizontally scale beyond 1 worker/instance without moving the limiter to Redis.

## ADR-003: Hybrid Deterministic Guardrails + Single `LLMProvider` Interface
- **Decision:** Wrap the LLM behind a single `LLMProvider` protocol (`GeminiProvider` + offline `HeuristicProvider`) and enforce legal/brand safety (`STOP`, prompt injection, abuse, discount/refund refusal, Sunday/date window, pincode format, confirmation gate, post-LLM promise check) deterministically in code.
- **Why:** Guarantees zero hallucinated discounts, zero unconfirmed writes, zero false-positive opt-outs, and keeps the 300-sample eval/CI fast and free.
- **Trade-off:** Heuristic fallback handles structured pilot patterns reliably but does not replace Gemini for unconstrained phrasing in production.

## ADR-004: Same-Origin Next.js Proxy for Console APIs
- **Decision:** Proxy `/v1/*` and `/health` through `next.config.mjs` rewrites to `BACKEND_URL`.
- **Why:** Keeps `HttpOnly; SameSite=Lax` session cookies same-origin between Vercel Hobby and Render without fragile cross-site cookie flags or CORS token workarounds.
- **Trade-off:** Adds one lightweight proxy hop for console/chat API calls. Evaluators call Render directly for `/api/eval/*`.
