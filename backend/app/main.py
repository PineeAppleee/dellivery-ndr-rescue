from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from cryptography.fernet import Fernet
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import chat, console, eval_hooks, health, webhooks
from app.config import Settings, get_settings
from app.db.base import make_engine, make_session_factory
from app.integrations.llm import GeminiProvider, HeuristicProvider, LLMProvider
from app.integrations.rate_limiter import KeyedPriorityRateLimiter
from app.integrations.tms_client import TmsClient
from app.logging_setup import configure_logging, request_id_ctx
from app.security import FieldCipher
from app.services.auth import seed_default_users
from app.workers.runner import run_background_workers

logger = logging.getLogger(__name__)


def _build_llm(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "gemini" and settings.gemini_api_key:
        return GeminiProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            min_interval_seconds=settings.gemini_min_interval_seconds,
            timeout_seconds=settings.gemini_timeout_seconds,
            max_output_tokens=settings.gemini_max_output_tokens,
            thinking_level=settings.gemini_thinking_level,
            max_history_messages=settings.llm_history_max_messages,
            max_history_chars=settings.llm_history_max_chars_per_message,
        )
    if settings.llm_provider == "gemini" and not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY missing; falling back to HeuristicProvider")
    return HeuristicProvider()


_INSECURE_SESSION_SECRETS = frozenset(
    {"", "dev-session-secret-change-me-32chars", "replace-with-long-random-secret"}
)
_INSECURE_WEBHOOK_SECRETS = frozenset({"", "dev-webhook-secret", "replace-with-webhook-secret"})
_INSECURE_SEED_PASSWORDS = frozenset({"change-me-admin", "change-me-agent"})


def _validate_production_secrets(cfg: Settings) -> None:
    if not cfg.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY is required in production")
    if cfg.session_secret in _INSECURE_SESSION_SECRETS or len(cfg.session_secret) < 32:
        raise RuntimeError(
            "SESSION_SECRET must be set to a strong non-default value (>=32 chars) in production"
        )
    if cfg.webhook_secret in _INSECURE_WEBHOOK_SECRETS or len(cfg.webhook_secret) < 16:
        raise RuntimeError(
            "WEBHOOK_SECRET must be set to a strong non-default value (>=16 chars) in production"
        )
    if cfg.seed_admin_email and cfg.seed_admin_password in _INSECURE_SEED_PASSWORDS:
        raise RuntimeError("SEED_ADMIN_PASSWORD must be changed from the default in production")
    if cfg.seed_agent_email and cfg.seed_agent_password in _INSECURE_SEED_PASSWORDS:
        raise RuntimeError("SEED_AGENT_PASSWORD must be changed from the default in production")


def create_app(
    settings: Settings | None = None,
    *,
    llm_override: LLMProvider | None = None,
    tms_override: TmsClient | None = None,
    start_workers: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    enc_key = cfg.encryption_key
    if cfg.app_env == "production":
        _validate_production_secrets(cfg)
    elif not enc_key:
        enc_key = Fernet.generate_key().decode("ascii")
        logger.warning("Generated ephemeral ENCRYPTION_KEY for non-production run")
    cipher = FieldCipher(enc_key)

    engine = make_engine(cfg.database_url)
    session_factory = make_session_factory(engine)
    limiter = KeyedPriorityRateLimiter(limit_per_minute=cfg.tms_rate_limit_per_min)
    tms_client = tms_override or TmsClient(
        cfg.tms_base_url,
        limiter,
        timeout_seconds=cfg.tms_timeout_seconds,
        max_retries=cfg.tms_max_retries,
    )
    llm = llm_override or _build_llm(cfg)
    worker_wake_event = asyncio.Event()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop_event = asyncio.Event()
        worker_task: asyncio.Task[None] | None = None
        try:
            with session_factory() as s:
                seed_default_users(s, cfg)
        except Exception:
            logger.warning("Skipping user seeding before migrations")

        if start_workers:
            worker_task = asyncio.create_task(
                run_background_workers(
                    session_factory,
                    tms_client,
                    cipher,
                    cfg,
                    stop_event,
                    wake_event=worker_wake_event,
                )
            )
        try:
            yield
        finally:
            stop_event.set()
            if worker_task is not None:
                try:
                    await asyncio.wait_for(worker_task, timeout=5.0)
                except TimeoutError:
                    worker_task.cancel()
            if tms_override is None:
                await tms_client.aclose()
            if llm_override is None and hasattr(llm, "aclose"):
                await llm.aclose()
            engine.dispose()

    app = FastAPI(title="Dellivery NDR Rescue Agent", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.cipher = cipher
    app.state.tms_client = tms_client
    app.state.llm = llm
    app.state.worker_wake_event = worker_wake_event

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID", "X-Webhook-Token"],
    )

    class _BodySizeLimitMiddleware:
        """Pure ASGI guard enforcing max_request_body_bytes even for chunked bodies."""

        def __init__(self, asgi_app: Callable[..., Awaitable[None]], max_bytes: int) -> None:
            self._app = asgi_app
            self._max_bytes = max_bytes

        async def __call__(
            self,
            scope: dict[str, object],
            receive: Callable[[], Awaitable[dict[str, object]]],
            send: Callable[[dict[str, object]], Awaitable[None]],
        ) -> None:
            if scope.get("type") != "http":
                await self._app(scope, receive, send)
                return
            raw_headers = scope.get("headers")
            headers: dict[bytes, bytes] = (
                dict(raw_headers) if isinstance(raw_headers, (list, tuple)) else {}
            )
            cl = headers.get(b"content-length")
            if cl and cl.isdigit() and int(cl) > self._max_bytes:
                resp = JSONResponse(status_code=413, content={"detail": "Request body too large"})
                await resp(scope, receive, send)  # type: ignore[arg-type]
                return
            chunks: list[bytes] = []
            total = 0
            while True:
                msg = await receive()
                if msg.get("type") == "http.disconnect":
                    return
                raw_body = msg.get("body", b"")
                body = raw_body if isinstance(raw_body, bytes) else b""
                total += len(body)
                if total > self._max_bytes:
                    resp = JSONResponse(
                        status_code=413, content={"detail": "Request body too large"}
                    )
                    await resp(scope, receive, send)  # type: ignore[arg-type]
                    return
                chunks.append(body)
                if not msg.get("more_body", False):
                    break

            full_body = b"".join(chunks)
            sent = False

            async def replay_receive() -> dict[str, object]:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": full_body, "more_body": False}
                return {"type": "http.disconnect"}

            await self._app(scope, replay_receive, send)

    app.add_middleware(_BodySizeLimitMiddleware, max_bytes=cfg.max_request_body_bytes)

    @app.middleware("http")
    async def request_guard_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_ctx.set(req_id)
        try:
            resp = await call_next(request)
            if request.method in ("POST", "PATCH") and request.url.path.startswith(
                ("/v1/chat", "/webhooks", "/api/eval", "/v1/auth/demo")
            ):
                worker_wake_event.set()
            resp.headers["X-Request-ID"] = req_id
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            return resp
        finally:
            request_id_ctx.reset(token)

    app.include_router(health.router)
    app.include_router(eval_hooks.router)
    app.include_router(webhooks.router)
    app.include_router(chat.router)
    app.include_router(console.router)
    return app


app = create_app()
