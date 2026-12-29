// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { Badge } from "../components/Badge";
import { EntryPrice } from "../components/EntryPrice";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useActiveTrades } from "../lib/api/hooks";
import type { ActiveTrade } from "../lib/api/types";
import { formatDate, formatInteger, formatPercent, formatPrice } from "../lib/format";
import { EXIT_SIGNAL_LABEL, formatPnl, GUIDE_LINK_TEXT, GUIDE_PATH, MARKET_HOURS_NOTE, PAPER_NOTICE } from "../lib/trades";
import { Page } from "./page";
import "../styles/trackrecord.css";
import "../styles/trades.css";

/**
 * Active paper trades (FR-1523, DESIGN C-63): every open trade and the exit check the next daily
 * run applies. The check is the run's own, so a trade marked for exit here is exited by the run
 * (FR-1524). Read only.
 */
export function ActiveTrades() {
  const book = useActiveTrades();
  const exiting = book.data?.items.filter((a) => a.exit_signal !== null).length ?? 0;
  return (
    <Page title="Active paper trades">
      <p className="trades__lead">
        {PAPER_NOTICE} {MARKET_HOURS_NOTE} <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
      </p>
      {book.isPending ? (
        <Skeleton shape="table-row" label="Loading active paper trades" />
      ) : book.isError ? (
        <ErrorState title="Could not load active paper trades" {...errorView(book.error)} onRetry={() => void book.refetch()} retrying={book.isFetching} />
      ) : book.data.items.length === 0 ? (
        <EmptyState title="No open paper trades" body="Open trades appear here after an entry from a published pick is sent." />
      ) : (
        <section aria-label="Active paper trades" className="tr__section">
          <h2 className="tr__h3">
            {formatInteger(book.data.items.length)} open, {formatInteger(exiting)} marked for exit
            {book.data.as_of !== null ? `, prices as of ${formatDate(book.data.as_of)}` : ""}
          </h2>
          <div className="tr__scroll">
            <table className="table" aria-label="Active paper trades">
              <thead>
                <tr>
                  <th scope="col">Ticker</th>
                  <th scope="col">Side</th>
                  <th scope="col">Status</th>
                  <th scope="col">Shares</th>
                  <th scope="col">Entry (fill or limit)</th>
                  <th scope="col">Last close</th>
                  <th scope="col">Supertrend line</th>
                  <th scope="col">Stop</th>
                  <th scope="col">Sessions held</th>
                  <th scope="col">Exit due</th>
                  <th scope="col">Unrealized P&L (USD)</th>
                  <th scope="col">Next run</th>
                </tr>
              </thead>
              <tbody>
                {book.data.items.map((a) => (
                  <Row key={a.trade.id} a={a} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <Disclaimer payloadDisclaimer={book.data?.disclaimer} />
    </Page>
  );
}

function Row({ a }: { a: ActiveTrade }) {
  const t = a.trade;
  return (
    <tr className={a.exit_signal !== null ? "trades__row--exit" : undefined}>
      <td>
        <Link to={`/ticker/${t.symbol}`} className="mono">
          {t.symbol}
        </Link>
      </td>
      <td>{t.side === "buy" ? "Buy" : "Sell"}</td>
      <td>
        <Badge kind="neutral" label={t.status === "submitted" ? "entry sent" : t.status === "closing" ? "exit sent" : "held"} />
      </td>
      <td className="mono">{formatInteger(t.filled_shares ?? t.shares)}</td>
      <td className="mono">
        <EntryPrice side={t.side} fill={t.filled_avg_price} limit={t.limit_price} />
      </td>
      <td className="mono">{formatPrice(a.last_close)}</td>
      <td className="mono">
        {formatPrice(a.supertrend_line)}
        {a.line_distance_pct !== null ? <span className="trades__sub"> ({formatPercent(a.line_distance_pct)} away)</span> : null}
      </td>
      <td className="mono">
        {formatPrice(a.current_stop ?? t.stop_price)}
        {a.current_stop !== null && t.stop_price !== null && a.current_stop !== t.stop_price ? <span className="trades__sub"> (raised from {formatPrice(t.stop_price)})</span> : null}
        {a.stop_distance_pct !== null ? <span className="trades__sub"> ({formatPercent(a.stop_distance_pct)} away)</span> : null}
      </td>
      <td className="mono">{a.sessions_held === null ? "Not filled" : formatInteger(a.sessions_held)}</td>
      <td className="mono">{formatDate(t.exit_due_date)}</td>
      <td className="mono">{formatPnl(t.unrealized_pl)}</td>
      <td>
        {a.exit_signal === null ? (
          t.status === "submitted" ? (
            "Waiting for the entry fill"
          ) : (
            "Hold"
          )
        ) : (
          <Badge kind="warn" label={EXIT_SIGNAL_LABEL[a.exit_signal] ?? a.exit_signal} />
        )}
      </td>
    </tr>
  );
}
