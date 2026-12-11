# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Opt-in Alpaca PAPER trading of published picks (ADR-136, PRD FR-1500 to FR-1521).

Off by default. Orders go only to `https://paper-api.alpaca.markets`; no live endpoint exists in
code. Orders come only from published picks and deterministic evidence, never from LLM text.
"""
