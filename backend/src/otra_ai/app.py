"""FastAPI runtime for OTRA's AI features.

This service is intentionally separate from the data pipeline and from the
static site build. It holds the only copies of provider credentials, applies
rate/spend limits, validates request shape and returns safe errors.

Run locally:
    cd backend
    python -m otra_ai
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, AsyncIterator, Literal

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .brain import AIBrain
from .errors import (
    AIError,
    AIValidationError,
    ChainExhausted,
    PayloadTooLarge,
    RateLimited,
    ServiceDisabled,
)
from .prompts import PROMPT_VERSION
from .settings import AISettings
from .snapshot import SOURCE_LABELS, SnapshotView

logger = logging.getLogger("otra_ai")

DISCLAIMER = (
    "AI interpretation grounded in OTRA's published snapshot. "
    "Not investment advice. Correlation is not causation."
)
_SESSION = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_SOURCE_CONFIG = Path(__file__).resolve().parents[2] / "config" / "data_sources.json"
_SOURCE_URLS: dict[str, str] | None = None


def _source_url(source_id: str) -> str:
    """Return the publisher documentation URL for a source, never its API key."""
    global _SOURCE_URLS
    if _SOURCE_URLS is None:
        try:
            payload = json.loads(_SOURCE_CONFIG.read_text(encoding="utf-8"))
            _SOURCE_URLS = {
                str(item.get("id")): str(item.get("docs_url") or "")
                for item in payload.get("sources") or []
                if isinstance(item, dict) and item.get("id")
            }
        except (OSError, ValueError):
            _SOURCE_URLS = {}
    return _SOURCE_URLS.get(source_id, "")


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    route: str = Field(min_length=1, max_length=300)
    section: str = Field(default="", max_length=200)
    audience: Literal["student", "teacher", "professional"] = "student"
    series: list[str] = Field(default_factory=list, max_length=10)
    # Browser-supplied labels only. Values are always re-read from the snapshot.
    subject: str = Field(default="", max_length=160)
    details: dict[str, str] = Field(default_factory=dict, max_length=12)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage] = Field(min_length=1, max_length=12)
    route: str = Field(default="/", min_length=1, max_length=300)
    series: list[str] = Field(default_factory=list, max_length=10)


class SpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    section: str = Field(default="", max_length=120)


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class BodyLimitMiddleware:
    """Reject oversized bodies before they reach a handler."""

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                if int(raw_length) > self.max_bytes:
                    await _plain_413(send)
                    return
            except ValueError:
                await _plain_413(send)
                return
        consumed = 0
        started = False

        async def tracked_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        async def limited_receive():
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > self.max_bytes:
                    raise PayloadTooLarge("Request body is too large.")
            return message

        try:
            await self.app(scope, limited_receive, tracked_send)
        except PayloadTooLarge:
            if not started:
                await _plain_413(send)


async def _plain_413(send) -> None:
    body = json.dumps(
        {"error": {"code": "payload_too_large", "message": "Request body is too large."}}
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def create_app(
    settings: AISettings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    snapshot: SnapshotView | None = None,
) -> FastAPI:
    settings = settings or AISettings()
    brain = AIBrain(settings, transport=transport, snapshot=snapshot)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info("ai.start enabled=%s providers=%d", brain.enabled, len(brain.providers))
        try:
            yield
        finally:
            await brain.aclose()

    app = FastAPI(
        title="OTRA AI",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.brain = brain
    app.state.settings = settings

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "X-OTRA-Session"],
            max_age=600,
        )
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.ai_max_request_bytes)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("ai.request_failed id=%s path=%s", request_id, request.url.path)
            raise
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Request-ID", request_id)
        return response

    # --- error handling -------------------------------------------------
    @app.exception_handler(AIError)
    async def ai_error_handler(request: Request, exc: AIError):
        request_id = getattr(request.state, "request_id", "")
        if exc.status == 429:
            logger.info("ai.rate_limited path=%s id=%s", request.url.path, request_id)
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "code": exc.code,
                    "message": str(exc),
                    "request_id": request_id,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "The request did not pass validation.",
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception("ai.unhandled path=%s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "The AI service encountered an unexpected error.",
                }
            },
        )

    # --- request guards ---------------------------------------------------
    def guard(request: Request, session: str) -> None:
        if not brain.enabled:
            raise ServiceDisabled("The AI service is switched off.")
        if not _SESSION.match(session or ""):
            raise AIValidationError("A valid session identifier is required.")
        if not brain.budget.check():
            raise RateLimited("The daily AI budget is exhausted. Reference explanations still work.")
        client_ip = request.client.host if request.client else "unknown"
        if not brain.ip_window.hit(client_ip):
            raise RateLimited("Too many requests from this address. Try again later.")
        if not brain.session_window.hit(session):
            raise RateLimited("This session has reached its request limit. Try again later.")
        if not brain.concurrency.acquire():
            raise RateLimited("The AI service is busy. Try again in a moment.")

    # --- endpoints --------------------------------------------------------
    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        try:
            brain.snapshot.ensure_loaded()
            snapshot_ok = brain.snapshot.series_count > 0
        except AIError:
            snapshot_ok = False
        # Only providers a configured chain can route to count towards
        # readiness. A filled credential slot that is not in any chain cannot
        # answer a request, so it must not make the service advertise readiness.
        routed = brain.routed_keys()
        providers_configured = sum(
            1 for key in routed if brain.providers[key].configured
        )
        providers_available = sum(
            1 for key in routed if brain.circuits.is_available(key)
        )
        # Readiness means it can actually answer now: a loaded snapshot, the
        # feature switched on, at least one configured provider, and at least
        # one provider whose circuit is closed. Configuration alone is not
        # readiness. `/healthz` stays the pure liveness check.
        ready = (
            snapshot_ok
            and brain.enabled
            and providers_configured > 0
            and providers_available > 0
        )
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "status": "ready" if ready else "degraded",
                "snapshot": snapshot_ok,
                "ai_enabled": brain.enabled,
                "providers_configured": providers_configured,
                "providers_available": providers_available,
                "providers_configured_total": sum(
                    1 for spec in brain.providers.values() if spec.configured
                ),
                "research_enabled": settings.ai_research_enabled,
                "reason": (
                    None
                    if ready
                    else "no_provider_configured"
                    if providers_configured == 0
                    else "all_providers_cooling_down"
                    if providers_available == 0
                    else "snapshot_unavailable"
                    if not snapshot_ok
                    else "ai_disabled"
                ),
            },
        )

    @app.get("/api/v1/ai/status")
    async def status() -> dict[str, Any]:
        return brain.status()

    @app.post("/api/v1/ai/providers/check")
    async def providers_check(
        request: Request,
        session: Annotated[str, Header(alias="X-OTRA-Session")] = "",
    ) -> dict[str, Any]:
        """Live provider check. One minimal completion per configured slot."""
        guard(request, session)
        try:
            rows = await brain.check_providers()
        finally:
            brain.concurrency.release()
        return {
            "checkedAt": datetime.now(timezone.utc).isoformat(),
            "providers": rows,
            "ready": any(row.get("ok") for row in rows),
        }

    @app.post("/api/v1/ai/explain")
    async def explain(
        body: ExplainRequest,
        request: Request,
        session: Annotated[str, Header(alias="X-OTRA-Session")] = "",
    ) -> JSONResponse:
        guard(request, session)
        try:
            outcome = await brain.explain(
                route=body.route,
                series_ids=body.series,
                explanation_id=body.id,
                section=body.section,
                audience=body.audience,
                subject=body.subject,
                details=body.details,
            )
        except ChainExhausted:
            raise
        finally:
            brain.concurrency.release()

        sources = [
            {
                "id": source,
                "label": SOURCE_LABELS.get(source, source),
                "url": _source_url(source),
            }
            for source in outcome.sources
        ]
        known_urls = {item["url"] for item in sources if item.get("url")}
        for item in outcome.page_sources:
            if item.get("url") and item["url"] not in known_urls:
                sources.append(item)
                known_urls.add(item["url"])
        return JSONResponse(
            content={
                "explanation": outcome.sections,
                "meta": {
                    "provider": outcome.provider,
                    "model": outcome.model,
                    "latency_ms": outcome.latency_ms,
                    "cached": outcome.cached,
                    "fallback_used": outcome.fallback_used,
                    "prompt_version": PROMPT_VERSION,
                },
                "context": {
                    "snapshot_generated_at": outcome.snapshot_generated_at,
                    "snapshot_digest": outcome.snapshot_digest,
                    "series": outcome.series_ids,
                    "sources": sources,
                },
                "disclaimer": DISCLAIMER,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/v1/ai/chat")
    async def chat(
        body: ChatRequest,
        request: Request,
        session: Annotated[str, Header(alias="X-OTRA-Session")] = "",
    ) -> StreamingResponse:
        if body.messages[-1].role != "user":
            raise AIValidationError("The last message must come from the user.")
        total = sum(len(m.content) for m in body.messages)
        if total > settings.ai_max_input_chars:
            raise AIValidationError("The conversation is too long for one request.")

        guard(request, session)
        history = [{"role": m.role, "content": m.content} for m in body.messages]

        async def events() -> AsyncIterator[str]:
            try:
                async for name, payload in brain.chat_events(
                    route=body.route, series_ids=body.series, history=history
                ):
                    yield _sse(name, payload)
            except AIError as exc:
                yield _sse("error", {"code": exc.code, "message": str(exc)})
            finally:
                brain.concurrency.release()

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/v1/ai/speech")
    async def speech(
        body: SpeechRequest,
        request: Request,
        session: Annotated[str, Header(alias="X-OTRA-Session")] = "",
    ) -> Response:
        guard(request, session)
        try:
            audio, media_type = await brain.tts.synthesize(body.text)
        finally:
            brain.concurrency.release()
        brain.budget.record(0)
        return Response(
            content=audio,
            media_type=media_type,
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'inline; filename="otra-narration"',
            },
        )

    return app

