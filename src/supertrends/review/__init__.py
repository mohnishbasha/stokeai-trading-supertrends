# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Advisory language-model reviews of picks, runs and the scoring config (ADR-138).

A review is written after a run is published and stored in `model_reviews`. Nothing in scoring,
ranking, selection or paper trading reads it: the engine has no import of this package, and a
test asserts that. A scoring suggestion is text for the owner, who edits `config/scoring.yaml`
by hand in a reviewed PR; no code path writes the config.
"""
