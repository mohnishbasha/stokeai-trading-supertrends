// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { TradingStatusResponse } from "./api/types";
import { formatPercent, formatSigned, MISSING } from "./format";

export const GUIDE_PATH = "/guide/risk-and-trades";
export const GUIDE_LINK_TEXT = "How risk and paper trades work";
/**
 * Accessible name of the header "Guide" link. It starts with the visible word so speech input
 * users can say "Guide" (WCAG 2.5.3 label in name; axe label-content-name-mismatch).
 */
export const GUIDE_NAV_LABEL = `Guide: ${GUIDE_LINK_TEXT}`;

/** Copy for the Trades page (ADR-136). Paper only: no real money is ever involved. */
export const PAPER_NOTICE =
  "Simulated paper trades on an Alpaca paper account. No real money is involved, and past paper results do not predict future results.";

export const EXIT_REASON_LABEL: Record<string, string> = {
  invalidated: "Invalidated (daily close below the Supertrend line)",
  stop: "Catastrophic stop",
  sell_signal: "Sell pick on a held ticker",
  time: "Time exit (hold limit reached)",
  manual: "Closed by the owner",
};

/** What the next daily run does with an open trade (FR-1524). Null means the trade is held. */
export const EXIT_SIGNAL_LABEL: Record<string, string> = {
  invalidated: "Exit next session: daily close through the Supertrend line",
  sell_signal: "Exit next session: sell pick on this ticker",
  time: "Exit next session: hold limit reached",
  stop: "Stopped out",
  manual: "Exit sent by the owner",
};

/** Paper orders never use extended hours: they execute only in the regular session. */
export const MARKET_HOURS_NOTE =
  "Orders execute only in regular market hours (9:30 to 16:00 ET, half days to 13:00). The daily run sends orders after the close, so they wait for the next session.";

export const JOURNAL_EVENT_LABEL: Record<string, string> = {
  intent: "Order planned",
  submitted: "Order sent",
  status: "Broker status",
  fill: "Filled",
  stop_submitted: "Stop raised",
  exit_submitted: "Exit sent",
  closed: "Closed",
  skipped: "Skipped",
  error: "Error",
};

export type Gate = TradingStatusResponse["gate"];

export function gateBanner(gate: Gate): { lead: string; detail: string } {
  switch (gate) {
    case "on":
      return {
        lead: "Paper trading is on.",
        detail: "After each published run, Super Trends places simulated orders on the Alpaca paper account from the published picks only.",
      };
    case "key_missing":
      return {
        lead: "Paper trading is enabled, but the paper key pair is missing.",
        detail: "No orders are placed. Set SUPERTRENDS_ALPACA_TRADING_KEY_ID and SUPERTRENDS_ALPACA_TRADING_SECRET_KEY on the server.",
      };
    case "off":
      return {
        lead: "Paper trading is off.",
        detail: "No orders are placed. The owner can opt in on the server; see the guide.",
      };
  }
}

/** Money in US dollars with an explicit sign, two decimals, for example "+174.00". */
export function formatPnl(value: number | null | undefined): string {
  return formatSigned(value, 2);
}

/** A ratio from 0 to 1 shown as a percent; "n/a" when there is no sample. */
export function formatRate(value: number | null | undefined): string {
  return value === null || value === undefined ? MISSING : formatPercent(value * 100);
}
