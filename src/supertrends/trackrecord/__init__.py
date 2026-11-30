# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Track record: outcome tracker, statistics and backtest (FR-6xx).

* `returns`: pure forward-return math shared by the live tracker and the backtest.
* `outcomes`: database side of outcome measurement (ARCHITECTURE section 4.5).
* `stats`: pure track-record statistics shared by live and backtest reads.
* `queries`: database reads behind the track-record and backtests API.
"""
