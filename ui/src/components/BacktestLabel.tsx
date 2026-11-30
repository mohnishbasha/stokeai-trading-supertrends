// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { HYPOTHETICAL_TEXT } from "../lib/trackRecord";
import { Glyph } from "./Glyph";

/** DESIGN C-38: the strip that marks anything derived from a backtest as hypothetical. */
export function BacktestLabel() {
  return (
    <p className="backtest-label" role="note">
      <Glyph shape="warn" />
      <span>{HYPOTHETICAL_TEXT}</span>
    </p>
  );
}
