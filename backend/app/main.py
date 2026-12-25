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
        )
    if settings.llm_provider == "gemini" and not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY missing; falling back to HeuristicProvider")
    return HeuristicProvider()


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
    if not enc_key:
        if cfg.app_env == "production":
            raise RuntimeError("ENCRYPTION_KEY is required in production")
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
                run_background_workers(session_factory, tms_client, cipher, cfg, stop_event)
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
            engine.dispose()

    app = FastAPI(title="Dellivery NDR Rescue Agent", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.cipher = cipher
    app.state.tms_client = tms_client
    app.state.llm = llm

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_guard_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_ctx.set(req_id)
        try:
            cl = request.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > cfg.max_request_body_bytes:
                return JSONResponse(status_code=413, content={"detail": "Request body too large"})
            resp = await call_next(request)
            resp.headers["X-Request-ID"] = req_id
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
