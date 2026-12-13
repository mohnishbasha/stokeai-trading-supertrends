// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { Badge } from "../components/Badge";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useTradeJournal, type JournalParams } from "../lib/api/hooks";
import type { JournalEntry, JournalEvent } from "../lib/api/types";
import { formatDate, formatInteger, formatPercent, formatPrice, formatSigned, formatScore } from "../lib/format";
import { EXIT_REASON_LABEL, formatPnl, GUIDE_LINK_TEXT, GUIDE_PATH, JOURNAL_EVENT_LABEL, MARKET_HOURS_NOTE, PAPER_NOTICE } from "../lib/trades";
import { Page } from "./page";
import { TradesNav } from "./TradesNav";
import "../styles/trackrecord.css";
import "../styles/trades.css";

const PAGE_SIZE = 50;
type Outcome = NonNullable<JournalParams["outcome"]>;

/**
 * Trade journal (FR-1522, DESIGN C-64): one entry per executed paper trade, kept automatically from
 * the pick, the order plan, the fills and the exit. Deterministic; no narrative text. Read only.
 */
export function TradeJournal() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("outcome");
  const outcome: Outcome | undefined = raw === "open" || raw === "closed" ? raw : undefined;
  const journal = useTradeJournal(outcome === undefined ? { limit: PAGE_SIZE } : { outcome, limit: PAGE_SIZE });
  return (
    <Page title="Trade journal">
      <TradesNav />
      <p className="trades__lead">
        {PAPER_NOTICE} {MARKET_HOURS_NOTE} <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
      </p>
      <form className="trades__filters" aria-label="Filters" onSubmit={(e) => e.preventDefault()}>
        <label className="tr__field">
          <span>Outcome</span>
          <select value={outcome ?? ""} onChange={(e) => setParams(e.target.value === "" ? {} : { outcome: e.target.value }, { replace: true })}>
            <option value="">All</option>
            <option value="open">Open</option>
            <option value="closed">Closed</option>
          </select>
        </label>
      </form>
      {journal.isPending ? (
        <Skeleton shape="table-row" label="Loading the trade journal" />
      ) : journal.isError ? (
        <ErrorState title="Could not load the trade journal" {...errorView(journal.error)} onRetry={() => void journal.refetch()} retrying={journal.isFetching} />
      ) : journal.data.total === 0 ? (
        <EmptyState title="No executed paper trades yet" body="A journal entry is written for every paper trade that fills." />
      ) : (
        <section aria-label="Journal entries" className="trades__journal">
          <h2 className="tr__h3">
            {formatInteger(journal.data.items.length)} of {formatInteger(journal.data.total)} entries, newest fill first
          </h2>
          {journal.data.items.map((e) => (
            <Entry key={e.trade.id} e={e} />
          ))}
        </section>
      )}
      <Disclaimer payloadDisclaimer={journal.data?.disclaimer} />
    </Page>
  );
}

function Entry({ e }: { e: JournalEntry }) {
  const t = e.trade;
  const closed = t.status === "closed";
  const title = `${t.symbol} ${t.side === "buy" ? "buy" : "sell"}, filled ${formatDate(t.filled_at?.slice(0, 10))}`;
  return (
    <article className="trades__entry" aria-label={title}>
      <header className="trades__entry-head">
        <h3>
          <Link to={`/ticker/${t.symbol}`} className="mono">
            {t.symbol}
          </Link>{" "}
          {t.side === "buy" ? "Buy" : "Sell"}
        </h3>
        <Badge kind="neutral" label={closed ? "closed" : "open"} />
        {e.fill_in_regular_hours === false || e.exit_in_regular_hours === false ? <Badge kind="warn" label="Executed outside regular hours" /> : null}
      </header>
      <dl className="trades__facts">
        <Fact term="Pick">
          <Link to={`/date/${t.trade_date}`}>{formatDate(t.trade_date)}</Link>
          {e.pick_rank !== null ? `, rank ${e.pick_rank}, score ${formatScore(e.pick_score)}, ${e.pick_band ?? ""} confidence` : ""}
        </Fact>
        <Fact term="Plan">
          {formatInteger(t.shares)} shares, limit {formatPrice(t.limit_price)}, stop {formatPrice(t.stop_price)}, exit by {formatDate(t.exit_due_date)}
        </Fact>
        {e.current_stop !== null && t.stop_price !== null && e.current_stop !== t.stop_price ? (
          <Fact term="Stop raised">
            to {formatPrice(e.current_stop)} (risk and R stay on the planned stop)
          </Fact>
        ) : null}
        <Fact term="Risk">
          {formatPrice(e.risk_per_share)} per share, {formatPrice(e.initial_risk_usd)} USD in all
        </Fact>
        <Fact term="Fill">
          {formatInteger(t.filled_shares)} at {formatPrice(t.filled_avg_price)} (slippage {formatSigned(e.slippage, 2)} against the signal close)
        </Fact>
        {closed ? (
          <Fact term="Outcome">
            {EXIT_REASON_LABEL[t.exit_reason ?? ""] ?? t.exit_reason} at {formatPrice(t.exit_price)}: {formatPnl(t.realized_pl)} USD, {formatPercent(e.return_pct)},{" "}
            {e.r_multiple === null ? "R n/a" : `${formatSigned(e.r_multiple, 2)} R`}, {formatInteger(e.sessions_held)} sessions
          </Fact>
        ) : (
          <Fact term="Open">
            {formatPnl(t.unrealized_pl)} USD unrealized, {formatInteger(e.sessions_held)} sessions held
          </Fact>
        )}
      </dl>
      <ol className="trades__timeline" aria-label={`Timeline for ${t.symbol}`}>
        {e.events.map((ev, i) => (
          <li key={i}>
            <span className="mono">{ev.at.slice(0, 16).replace("T", " ")} UTC</span> {JOURNAL_EVENT_LABEL[ev.kind] ?? ev.kind}
            {describe(ev)}
          </li>
        ))}
      </ol>
    </article>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function describe(ev: JournalEvent): string {
  const parts = Object.entries(ev.detail)
    .filter(([, v]) => v !== null && v !== "")
    .map(([k, v]) => `${k.replace(/_/g, " ")} ${String(v)}`);
  return parts.length === 0 ? "" : `: ${parts.join(", ")}`;
}
