# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""FastAPI application factory.

Liveness, readiness (database reachable and migrations at head), Prometheus metrics, the
observability middleware, RFC 9457 problem responses, the /api/v1 router, and the built UI
bundle. Add API routes to `supertrends.api.router.api_router`.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TextIO

import structlog
from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.routing import Route

from supertrends.api.collector import RunMetricsCollector
from supertrends.api.deps import EngineDep, build_engine
from supertrends.api.metrics import HttpMetrics
from supertrends.api.middleware import ObservabilityMiddleware
from supertrends.api.problems import ProblemError, install_problem_handlers
from supertrends.api.ratelimit import WriteRateLimiter
from supertrends.api.router import api_router
from supertrends.api.security_headers import SecurityHeadersMiddleware
from supertrends.api.ui import SpaStaticFiles
from supertrends.data import db
from supertrends.logs import configure_logging
from supertrends.settings import Settings, load_settings
from supertrends.version import get_commit, get_version

DEFAULT_UI_DIR = "ui/dist"
log = structlog.get_logger("supertrends.api")


def create_app(
    ui_dir: Path | None = None,
    *,
    settings: Settings | None = None,
    log_stream: TextIO | None = None,
) -> FastAPI:
    """Build the ASGI application.

    `settings` defaults to the environment (SUPERTRENDS_*). The UI bundle is served from
    ui_dir, or SUPERTRENDS_UI_DIR, when that directory exists.
    """
    settings = settings or load_settings()
    configure_logging(settings, stream=log_stream)
    metrics = HttpMetrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        engine = getattr(app.state, "engine", None)
        if engine is not None:
            engine.dispose()

    app = FastAPI(title="Super Trends Market Agent", version=get_version(), lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = None
    app.state.write_limiter = WriteRateLimiter(settings.write_rate_per_min)

    def _engine() -> Engine:
        if app.state.engine is None:
            app.state.engine = build_engine(settings)
        engine: Engine = app.state.engine
        return engine

    metrics.registry.register(RunMetricsCollector(_engine, deadline=settings.publication_deadline))
    install_problem_handlers(app)
    app.add_middleware(ObservabilityMiddleware, settings=settings, metrics=metrics)
    app.add_middleware(SecurityHeadersMiddleware)  # outermost: also covers 421 and 500

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Liveness. No database access."""
        return {"status": "ok", "version": get_version(), "commit": get_commit()}

    @app.get("/readyz")
    def readyz(engine: EngineDep) -> dict[str, str]:
        """Readiness: the database answers and its schema is at or ahead of this build, else 503.

        A revision unknown to this build means a newer release migrated further (a rollback
        keeps the newer schema, ADR-117); expand and contract keeps it usable, so it is ready
        with a `schema_ahead` warning (ADR-133).
        """
        try:
            current = db.database_revision(engine)
        except SQLAlchemyError as exc:
            log.warning("not_ready", reason="database_unreachable", exc_type=type(exc).__name__)
            raise _not_ready("database_unreachable", "The database is unreachable.") from None
        status = db.classify_revision(current)
        if status == "behind":
            log.warning("not_ready", reason="migrations_behind")
            raise _not_ready("migrations_behind", "Database migrations are not at head.")
        if status == "ahead":
            log.warning("schema_ahead", revision=current, head=db.head_revision())
        return {"status": "ready", "migrations": status}

    @app.get("/metrics", include_in_schema=False)
    def metrics_endpoint(_request: Request) -> Response:
        """Prometheus text exposition."""
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    app.include_router(api_router)
    _mount_mcp(app, settings)

    static = ui_dir or Path(os.environ.get("SUPERTRENDS_UI_DIR", DEFAULT_UI_DIR))
    if static.is_dir():
        app.mount("/", SpaStaticFiles(directory=static, html=True), name="ui")

    return app


def _mount_mcp(app: FastAPI, settings: Settings) -> None:
    """Serve MCP over Streamable HTTP at /mcp (ARCHITECTURE 6.3), before the UI mount."""
    from supertrends.mcp.server import MCP_PATH, McpHttpEndpoint  # noqa: PLC0415 (import cycle)

    app.router.routes.append(
        Route(MCP_PATH, McpHttpEndpoint(app, settings), include_in_schema=False)
    )


def _not_ready(reason: str, detail: str) -> ProblemError:
    return ProblemError(
        503, "not-ready", detail, title="Service not ready", extra={"reason": reason}
    )
