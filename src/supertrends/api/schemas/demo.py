# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Response model of `GET /api/v1/demo` (ARCHITECTURE section 10, Demo mode; S4-T09)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

__all__ = ["DemoFunction", "DemoResponse"]


class DemoFunction(BaseModel):
    """One row of the demo matrix with its live status."""

    function: str
    sprint: int = Field(description="The sprint that adds the function's check.")
    screen: str = Field(description="The UI route that shows the function, such as /runs.")
    status: Literal["PASS", "FAIL", "SKIP"]
    detail: str = Field(description="What was checked, or why it failed or was skipped.")


class DemoResponse(BaseModel):
    """Demo mode is on: the banner copy and the demo matrix, checked read-only."""

    banner: str
    checked_at: dt.datetime
    functions: list[DemoFunction]
