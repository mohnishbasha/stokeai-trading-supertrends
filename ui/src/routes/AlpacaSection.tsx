// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId } from "react";
import { Link } from "react-router";
import { useStatus, useTradingStatus } from "../lib/api/hooks";
import { gateBanner, GUIDE_LINK_TEXT, GUIDE_PATH } from "../lib/trades";

const HEALTH_WORD: Readonly<Record<string, string>> = {
  ok: "healthy",
  degraded: "degraded",
  unconfigured: "not configured",
  unreachable: "unreachable",
};

/**
 * Alpaca on the Settings screen (ADR-136, DESIGN C-62): market data and paper trading status, read
 * only. Alpaca keys are set on the server; this screen never accepts, stores, or shows them.
 */
export function AlpacaSection() {
  const headingId = useId();
  const status = useStatus();
  const trading = useTradingStatus();
  const market = status.data?.providers.market;
  const marketText =
    market === undefined
      ? status.isError
        ? "Market data status unavailable."
        : "Loading market data status."
      : market.name === "alternate"
        ? `Alpaca market data is the market data provider: ${HEALTH_WORD[market.status] ?? market.status}.`
        : `Alpaca market data is not in use (the market data provider is ${market.name}).`;
  const tradingText =
    trading.data !== undefined
      ? `${gateBanner(trading.data.gate).lead}${trading.data.breaker.tripped ? " The drawdown breaker has tripped." : ""}`
      : trading.isError
        ? "Paper trading status unavailable."
        : "Loading paper trading status.";
  return (
    <section aria-labelledby={headingId} className="card">
      <h2 id={headingId} className="card__heading">
        Alpaca
      </h2>
      <ul className="providers__list">
        <li>
          <strong>Market data</strong> <span>{marketText}</span>
        </li>
        <li>
          <strong>Paper trading</strong> <span>{tradingText}</span>
        </li>
      </ul>
      <p>
        Alpaca keys are set on the server only, as environment variables or a Kubernetes Secret, and are never entered here. Market data
        uses <code>SUPERTRENDS_MARKET_PROVIDER=alternate</code> with <code>SUPERTRENDS_ALTERNATE_API_KEY</code>. Paper trading is a separate,
        opt-in paper key pair: <code>SUPERTRENDS_TRADING_ENABLED=true</code>, <code>SUPERTRENDS_ALPACA_TRADING_KEY_ID</code>, and{" "}
        <code>SUPERTRENDS_ALPACA_TRADING_SECRET_KEY</code>. Paper trades are simulated; no real money is involved.
      </p>
      <p>
        <Link to="/trades">See paper trades</Link> · <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
      </p>
    </section>
  );
}
