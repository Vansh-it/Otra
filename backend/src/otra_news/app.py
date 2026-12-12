"""HTTP runtime for the live OTRA Times edition.

    python -m otra_news serve            # 127.0.0.1:8788
    python -m otra_news daemon           # refresh every 15 minutes

The static site keeps its baked edition and works with this service offline.
When the service is reachable, the open front page revalidates against it and
can pick up a newer validated edition without waiting for a rebuild.

Endpoints
---------
GET  /times/live.json        newest validated edition (ETag, 304 supported)
GET  /times/status.json      last attempt and source health
POST /times/refresh          nudge a refresh; off unless explicitly enabled
GET  /healthz                service is running
GET  /readyz                 an edition is currently readable

The refresh endpoint requires ``TIMES_REFRESH_TOKEN`` and is rate-limited by
the same serialised gate the daemon bypasses. It never returns a fake success:
a failed fetch reports ``ok: false`` and the previous edition stays in place.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .live import (
    LIVE_CACHE_CONTROL,
    STATUS_CACHE_CONTROL,
    RefreshGate,
    load_live,
    refresh_summary,
)
from .refresh import news_status, refresh_edition

log = logging.getLogger(__name__)


def default_root() -> Path:
    return Path(__file__).resolve().parents[2] / "snapshots" / "times"


def _allowed_origins() -> list[str]:
    raw = os.environ.get("TIMES_ALLOWED_ORIGINS", "")
    values = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    # Exact origins only, never a wildcard: the feed is public data, but an
    # open CORS policy lets any page read and embed it.
    return [value for value in values if value.startswith(("http://", "https://"))]


def _token_ok(token: str | None) -> bool:
    expected = os.environ.get("TIMES_REFRESH_TOKEN", "")
    return bool(expected) and token == expected


_ALLOW_REFRESH = lambda: os.environ.get("TIMES_ALLOW_REFRESH") == "1"


def create_app(root: Path | None = None, *, min_words: int = 1200) -> FastAPI:
    root = root or default_root()
    gate = RefreshGate()
    app = FastAPI(title="OTRA Times live edition", version="1.0.0")
    origins = _allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["If-None-Match", "X-Refresh-Token", "Content-Type"],
            expose_headers=["ETag", "Cache-Control"],
            max_age=600,
        )

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"ok": True, "service": "otra-news", "root": str(root.name)}

    @app.get("/readyz")
    def readyz() -> Response:
        live = load_live(root, min_words=min_words)
        body = {"ready": live.ok, "editionId": (live.edition or {}).get("id")}
        return JSONResponse(body, status_code=200 if live.ok else 503)

    @app.get("/times/live.json")
    def live_edition(request: Request) -> Response:
        live = load_live(root, min_words=min_words)
        headers = {"Cache-Control": LIVE_CACHE_CONTROL}
        if live.etag:
            headers["ETag"] = live.etag
        if not live.ok:
            # 503, not an empty 200: a reader must not mistake a missing
            # edition for a newspaper with no news.
            return JSONResponse(
                {
                    "schemaVersion": 1,
                    "ok": False,
                    "edition": None,
                    "integrity": live.integrity,
                    "lastAttempt": live.status,
                },
                status_code=503,
                headers={**headers, "Cache-Control": "no-store"},
            )
        if live.etag and request.headers.get("if-none-match") == live.etag:
            return Response(status_code=304, headers=headers)
        return JSONResponse(live.as_dict(), headers=headers)

    @app.get("/times/status.json")
    def status() -> Response:
        payload = news_status(root)
        return JSONResponse(payload, headers={"Cache-Control": STATUS_CACHE_CONTROL})

    @app.post("/times/refresh")
    def refresh(x_refresh_token: str | None = Header(default=None)) -> Response:
        if not _ALLOW_REFRESH():
            return JSONResponse(
                {
                    "ok": False,
                    "reason": "refresh_disabled",
                    "note": "Set TIMES_ALLOW_REFRESH=1 to allow a visitor-triggered refresh.",
                },
                status_code=403,
            )
        if not _token_ok(x_refresh_token):
            return JSONResponse({"ok": False, "reason": "unauthorised"}, status_code=401)
        if not gate.acquire():
            return JSONResponse(
                {"ok": False, "reason": "refresh_in_progress_or_too_recent"},
                status_code=429,
            )

        def run() -> None:
            try:
                report = refresh_edition(root=root, min_words=min_words, now=None)
                log.info("visitor refresh finished: %s", refresh_summary(report))
            except Exception:  # noqa: BLE001 - the gate must always be released
                log.exception("visitor refresh failed")
            finally:
                gate.release()

        threading.Thread(target=run, name="otra-news-refresh", daemon=True).start()
        return JSONResponse({"ok": True, "started": True, "note": "Refresh started."}, status_code=202)

    return app


def serve(root: Path | None = None, *, host: str = "127.0.0.1", port: int = 8788) -> None:
    import uvicorn

    uvicorn.run(create_app(root), host=host, port=port, log_level="info")
