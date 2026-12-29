// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link, useSearchParams } from "react-router";
import { Badge } from "../components/Badge";
import { EntryPrice } from "../components/EntryPrice";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Glyph } from "../components/Glyph";
import { Skeleton } from "../components/Skeleton";
import { StatTile } from "../components/StatTile";
import { errorView } from "../lib/api/client";
import { useTrades, useTradesSummary, useTradingStatus } from "../lib/api/hooks";
import type { PaperTrade, TradeSummaryResponse, TradingStatusResponse } from "../lib/api/types";
import { formatDate, formatInteger, formatPercent, formatPrice } from "../lib/format";
import { EXIT_REASON_LABEL, formatPnl, formatRate, gateBanner, GUIDE_LINK_TEXT, GUIDE_PATH, PAPER_NOTICE } from "../lib/trades";
import { Page } from "./page";
import "../styles/trackrecord.css";
import "../styles/trades.css";

const PAGE_SIZE = 50;

/** Paper trades (ADR-136, DESIGN C-60): status, statistics with n, and every trade. Read only. */
export function Trades() {
  const [params, setParams] = useSearchParams();
  const runDate = params.get("run_date") ?? "";
  const status = useTradingStatus();
  const summary = useTradesSummary();
  const trades = useTrades(runDate === "" ? { limit: PAGE_SIZE } : { run_date: runDate, limit: PAGE_SIZE });
  return (
    <Page title="Paper trades">
      <p className="trades__lead">
        {PAPER_NOTICE} <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
      </p>
      {status.data !== undefined ? <StatusBanner status={status.data} /> : null}
      {summary.data !== undefined ? <SummaryTiles data={summary.data} /> : null}
      <form className="trades__filters" aria-label="Filters" onSubmit={(e) => e.preventDefault()}>
        <label className="tr__field">
          <span>Run date</span>
          <input
            type="date"
            value={runDate}
            onChange={(e) => setParams(e.target.value === "" ? {} : { run_date: e.target.value }, { replace: true })}
          />
        </label>
      </form>
      {trades.isPending ? (
        <Skeleton shape="table-row" label="Loading paper trades" />
      ) : trades.isError ? (
        <ErrorState title="Could not load paper trades" {...errorView(trades.error)} onRetry={() => void trades.refetch()} retrying={trades.isFetching} />
      ) : trades.data.total === 0 ? (
        <Empty filtered={runDate !== ""} gate={status.data?.gate ?? "off"} />
      ) : (
        <TradeTable items={trades.data.items} total={trades.data.total} />
      )}
      <Disclaimer payloadDisclaimer={trades.data?.disclaimer} />
    </Page>
  );
}

function StatusBanner({ status }: { status: TradingStatusResponse }) {
  const { lead, detail } = gateBanner(status.gate);
  return (
    <div className={`trades__banner trades__banner--${status.gate}`} role="status">
      <Glyph shape={status.gate === "on" ? "info" : "warn"} />
      <div>
        <p>
          <strong>{lead}</strong> {detail}
        </p>
        {status.breaker.tripped ? (
          <p>
            <strong>Drawdown breaker tripped.</strong> The paper account fell {formatPercent(status.breaker.drawdown_pct)} from its peak (limit{" "}
            {formatPercent(status.breaker.limit_pct)}). No new entries until the owner runs <code>supertrends trades reset-breaker --yes</code>.
          </p>
        ) : null}
        {status.last_error !== null ? <p className="mono">Last error: {status.last_error}</p> : null}
      </div>
    </div>
  );
}

function SummaryTiles({ data }: { data: TradeSummaryResponse }) {
  const s = data.stats;
  const base = { n: s.n, small: s.small_sample };
  const tr = data.track_record;
  return (
    <section aria-label="Paper trade statistics" className="tr__section">
      <h2 className="tr__h3">Closed paper trades</h2>
      <div className="tr__tiles">
        <StatTile {...base} label="Realized P&L (USD)" value={formatPnl(s.realized_pl)} hint="Sum of profit and loss on closed paper trades." />
        <StatTile n={data.open_positions} small={false} label="Unrealized P&L (USD)" value={formatPnl(data.unrealized_pl)} hint="Open paper positions at the last synced price." />
        <StatTile {...base} label="Win rate" value={formatRate(s.win_rate)} hint="Share of closed paper trades with a profit." />
        <StatTile {...base} label="Average win (USD)" value={formatPnl(s.avg_win)} />
        <StatTile {...base} label="Average loss (USD)" value={formatPnl(s.avg_loss)} />
        <StatTile {...base} label="Expectancy (USD)" value={formatPnl(s.expectancy)} hint="Average profit or loss per closed paper trade." />
        <StatTile {...base} label="Max drawdown (USD)" value={formatPrice(s.max_drawdown)} hint="Largest fall of cumulative realized P&L from its peak." />
        <StatTile
          n={tr.n}
          small={tr.small_sample}
          label={`Track record hit rate, buys at ${tr.horizon_days} days`}
          value={formatRate(tr.hit_rate)}
          hint="Share of published buy picks that beat SPY over the same horizon, for comparison."
        />
      </div>
      <table className="table trades__reasons" aria-label="Exits by reason">
        <thead>
          <tr>
            <th scope="col">Exit reason</th>
            <th scope="col">Count</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(data.exits_by_reason).map(([reason, count]) => (
            <tr key={reason}>
              <td>{EXIT_REASON_LABEL[reason] ?? reason}</td>
              <td className="mono">{formatInteger(count)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Empty({ filtered, gate }: { filtered: boolean; gate: TradingStatusResponse["gate"] }) {
  if (filtered) return <EmptyState title="No paper trades on this run date" body="Pick another date or clear the filter." />;
  return (
    <div className="trades__empty">
      <EmptyState
        title="No paper trades yet"
        body={
          gate === "off"
            ? "Paper trading is off by default. To opt in, the owner sets SUPERTRENDS_TRADING_ENABLED=true and a separate Alpaca paper key pair on the server (Helm trading.enabled and a Kubernetes Secret). Keys are never entered here."
            : "Paper trades appear after the next published run."
        }
      />
      <p>
        <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
      </p>
    </div>
  );
}

function TradeTable({ items, total }: { items: readonly PaperTrade[]; total: number }) {
  return (
    <section aria-label="Paper trades" className="tr__section">
      <h2 className="tr__h3">
        Paper trades ({formatInteger(items.length)} of {formatInteger(total)}, newest first)
      </h2>
      <div className="tr__scroll">
        <table className="table" aria-label="Paper trades">
          <thead>
            <tr>
              <th scope="col">Run date</th>
              <th scope="col">Ticker</th>
              <th scope="col">Side</th>
              <th scope="col">Status</th>
              <th scope="col">Shares</th>
              <th scope="col">Entry (fill or limit)</th>
              <th scope="col">Stop</th>
              <th scope="col">Exit</th>
              <th scope="col">P&L (USD)</th>
              <th scope="col">Reason</th>
            </tr>
          </thead>
          <tbody>
            {items.map((t) => (
              <tr key={t.id}>
                <td className="mono">
                  <Link to={`/date/${t.trade_date}`} aria-label={`Picks of ${formatDate(t.trade_date)}`}>
                    {formatDate(t.trade_date)}
                  </Link>
                </td>
                <td>
                  <Link to={`/ticker/${t.symbol}`} className="mono">
                    {t.symbol}
                  </Link>
                </td>
                <td>{t.side === "buy" ? "Buy" : "Sell"}</td>
                <td>
                  <Badge kind={t.status === "skipped" || t.status === "rejected" || t.status === "error" ? "warn" : "neutral"} label={t.status} />
                </td>
                <td className="mono">{formatInteger(t.filled_shares ?? t.shares)}</td>
                <td className="mono">
                  <EntryPrice side={t.side} fill={t.filled_avg_price} limit={t.limit_price} />
                </td>
                <td className="mono">{formatPrice(t.stop_price)}</td>
                <td className="mono">{formatPrice(t.exit_price)}</td>
                <td className="mono">{formatPnl(t.realized_pl ?? t.unrealized_pl)}</td>
                <td>{t.exit_reason !== null ? (EXIT_REASON_LABEL[t.exit_reason] ?? t.exit_reason) : (t.skip_reason ?? "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
