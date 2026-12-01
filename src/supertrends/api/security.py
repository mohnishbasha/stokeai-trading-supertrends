# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Bearer-token auth for write endpoints (ARCHITECTURE 6.1 "Authentication", section 9)."""

from __future__ import annotations

import hmac
from typing import Annotated

import structlog
from fastapi import Depends, FastAPI, Header, Request

from supertrends.api.deps import SettingsDep
from supertrends.api.problems import ProblemError
from supertrends.api.ratelimit import WriteRateLimiter

log = structlog.get_logger("supertrends.api.security")


def require_write_token(
    request: Request,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Allow the request only with `Authorization: Bearer <SUPERTRENDS_API_TOKEN>`.

    Compared with `hmac.compare_digest`. Missing or wrong token raises 401 with no detail
    about which part failed. An unset token rejects every request. Attempts above
    `SUPERTRENDS_WRITE_RATE_PER_MIN` get 429 with `Retry-After` before the token is looked at.
    """
    check_write_rate(request.app)
    scheme, _, supplied = (authorization or "").partition(" ")
    expected = settings.api_token.get_secret_value().encode()
    ok = (
        bool(expected)
        and scheme.lower() == "bearer"
        and hmac.compare_digest(supplied.strip().encode(), expected)
    )
    if not ok:
        log.warning("auth_failed", error_code="unauthorized")
        raise ProblemError(
            401,
            "unauthorized",
            "A valid bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def check_write_rate(app: FastAPI) -> None:
    """Raise 429 when the process-wide write bucket is empty (no limiter installed: allow)."""
    limiter: WriteRateLimiter | None = getattr(app.state, "write_limiter", None)
    retry_after = limiter.try_acquire() if limiter is not None else 0
    if retry_after:
        log.warning("write_rate_limited", error_code="rate-limited")
        raise ProblemError(
            429,
            "rate-limited",
            "Too many write requests. Retry later.",
            headers={"Retry-After": str(retry_after)},
        )


WriteToken = Depends(require_write_token)
