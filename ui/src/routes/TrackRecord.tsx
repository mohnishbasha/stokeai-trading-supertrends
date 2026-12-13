// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { BandBadge, Badge } from "../components/Badge";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { HistogramChart } from "../components/HistogramChart";
import { OutcomeBadge } from "../components/OutcomeBadge";
import { Skeleton } from "../components/Skeleton";
import { Tabs } from "../components/Tabs";
import { errorView } from "../lib/api/client";
import { useStatus, useTrackRecord } from "../lib/api/hooks";
import { deriveStaleness } from "../lib/staleness";
import { StaleBanner } from "../components/StaleBanner";
import type { TrackRecordPick, TrackRecordResponse } from "../lib/api/types";
import { formatInteger, formatPrice, formatScore } from "../lib/format";
import {
  apiQuery,
  bandStats,
  BANDS,
  CONFIG_OPTION_LIMIT,
  formatExcess,
  formatHitRate,
  HIT_DEFINITION,
  HORIZONS,
  invalidRange,
  hasFilters,
  PAGE_SIZE,
  readView,
  resultAt,
  shortHash,
  worstFirst,
  writeView,
  type Filters,
  type Horizon,
  type Tab,
  type View,
} from "../lib/trackRecord";
import { Page } from "./page";
import { BacktestPanel } from "./TrackRecordBacktest";
import { ScoringReview } from "./ScoringReview";
import { SideTiles } from "./TrackRecordTiles";
import "../styles/trackrecord.css";

const TABS = [
  { id: "picks", label: "Picks and outcomes" },
  { id: "backtest", label: "Backtest (hypothetical)" },
] as const;

export function TrackRecord() {
  const [params, setParams] = useSearchParams();
  const view = readView(params);
  const update = (patch: Partial<View>) => setParams(writeView({ ...view, ...patch }), { replace: true });
  const status = useStatus();
  // Outcomes are computed per run, so only a failed, running or unknown run state is shown here.
  const staleness = deriveStaleness({ showing: null, status: status.data, failed: status.isError });
  const horizonTabs = HORIZONS.map((h) => ({ id: h, label: `${h} ${h === 1 ? "day" : "days"}` }));
  return (
    <Page title="Track record">
      <StaleBanner staleness={staleness} />
      <Tabs<Tab> label="Track record sections" tabs={TABS} value={view.tab} onChange={(tab) => update({ tab })} idBase="tr-main" />
      <div role="tabpanel" id="tr-main-panel" aria-labelledby={`tr-main-tab-${view.tab}`} className="tr__panel">
        <div className="tr__horizon">
          <span id="tr-horizon-label">Horizon, trading days after entry</span>
          <Tabs<Horizon> label="Horizon" tabs={horizonTabs} value={view.horizon} onChange={(horizon) => update({ horizon, offset: 0 })} idBase="tr-horizon" />
        </div>
        <div role="tabpanel" id="tr-horizon-panel" aria-labelledby={`tr-horizon-tab-${view.horizon}`}>
          {view.tab === "picks" ? <PicksPanel view={view} update={update} /> : <BacktestPanel view={view} update={update} />}
        </div>
      </div>
      <ScoringReview />
      <Disclaimer />
    </Page>
  );
}

type PanelProps = { view: View; update: (patch: Partial<View>) => void };

function PicksPanel({ view, update }: PanelProps) {
  const query = useTrackRecord(apiQuery(view.filters, PAGE_SIZE, view.offset));
  // Unfiltered request that only feeds the config version select.
  const options = useTrackRecord({ limit: CONFIG_OPTION_LIMIT, offset: 0 });
  const hashes = new Set<string>(options.data?.picks.map((p) => p.config_hash) ?? []);
  if (view.filters.config !== "") hashes.add(view.filters.config);
  const setFilters = (patch: Partial<Filters>) => update({ filters: { ...view.filters, ...patch }, offset: 0 });
  const bad = invalidRange(view.filters);

  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Loading the track record" />;
  } else if (query.isError) {
    body = <ErrorState title="Could not load the track record" {...errorView(query.error)} onRetry={() => void query.refetch()} retrying={query.isFetching} />;
  } else if (query.data === undefined) {
    body = null;
  } else {
    body = <Results data={query.data} view={view} update={update} onClear={() => update({ filters: { from: "", to: "", side: "", band: "", config: "" }, offset: 0 })} />;
  }
  return (
    <>
      <FilterBar filters={view.filters} hashes={[...hashes].sort()} onChange={setFilters} invalid={bad} />
      {body}
    </>
  );
}

function FilterBar({
  filters,
  hashes,
  onChange,
  invalid,
}: {
  filters: Filters;
  hashes: string[];
  onChange: (patch: Partial<Filters>) => void;
  invalid: boolean;
}) {
  const errorId = useId();
  return (
    <form className="tr__filters" aria-label="Filters" onSubmit={(e) => e.preventDefault()}>
      <label className="tr__field">
        <span>From</span>
        <input type="date" value={filters.from} aria-invalid={invalid ? true : undefined} aria-describedby={invalid ? errorId : undefined} onChange={(e) => onChange({ from: e.target.value })} />
      </label>
      <label className="tr__field">
        <span>To</span>
        <input type="date" value={filters.to} aria-invalid={invalid ? true : undefined} aria-describedby={invalid ? errorId : undefined} onChange={(e) => onChange({ to: e.target.value })} />
      </label>
      <label className="tr__field">
        <span>Side</span>
        <select value={filters.side} onChange={(e) => onChange({ side: e.target.value === "buy" ? "buy" : e.target.value === "sell" ? "sell" : "" })}>
          <option value="">All</option>
          <option value="buy">Buy</option>
          <option value="sell">Sell</option>
        </select>
      </label>
      <label className="tr__field">
        <span>Band</span>
        <select value={filters.band} onChange={(e) => onChange({ band: BANDS.find((b) => b === e.target.value) ?? "" })}>
          <option value="">All</option>
          {BANDS.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
      </label>
      <label className="tr__field">
        <span>Config version</span>
        <select value={filters.config} onChange={(e) => onChange({ config: e.target.value })}>
          <option value="">All versions</option>
          {hashes.map((h) => (
            <option key={h} value={h}>
              {shortHash(h)}
            </option>
          ))}
        </select>
      </label>
      {invalid ? (
        <p id={errorId} role="alert" className="tr__error">
          The start date is after the end date, so no picks can match.
        </p>
      ) : null}
    </form>
  );
}

function Results({
  data,
  view,
  update,
  onClear,
}: {
  data: TrackRecordResponse;
  view: View;
  update: (patch: Partial<View>) => void;
  onClear: () => void;
}) {
  const filtered = hasFilters(view.filters);
  if (data.picks_total === 0) {
    return filtered ? (
      <EmptyState
        title="No picks match these filters"
        body="Widen the date range or clear a filter. Statistics need at least one measured outcome."
        action={{ label: "Clear filters", onClick: onClear }}
      />
    ) : (
      <EmptyState
        title="No past picks yet"
        body="Outcomes appear after the first published pick has had at least one session. n = 0."
      />
    );
  }
  const sides = view.filters.side === "" ? (["buy", "sell"] as const) : ([view.filters.side] as const);
  const bands = bandStats(data.stats, view.horizon);
  return (
    <>
      <p className="tr__note">{HIT_DEFINITION} Entry is the next session's open.</p>
      {sides.map((side) => (
        <SideTiles key={side} stats={data.stats} side={side} horizon={view.horizon} />
      ))}
      {bands.length === 0 ? null : (
        <section aria-label="By band" className="tr__section">
          <h3 className="tr__h3">By band at {view.horizon} trading days</h3>
          <div className="tr__scroll">
            <table className="table" aria-label={`Statistics by band at ${view.horizon} trading days`}>
              <thead>
                <tr>
                  <th scope="col">Band</th>
                  <th scope="col">Side</th>
                  <th scope="col">n</th>
                  <th scope="col">Hit rate</th>
                  <th scope="col">Mean excess</th>
                  <th scope="col">Median excess</th>
                  <th scope="col">Worst</th>
                </tr>
              </thead>
              <tbody>
                {bands.map((s) => (
                  <tr key={`${s.side}:${s.band}`}>
                    <td>
                      <BandBadge band={s.band} />
                    </td>
                    <td>{s.side}</td>
                    <td className="mono">
                      n = {formatInteger(s.n)} {s.small_sample ? <Badge kind="warn" label="Small sample" /> : null}
                    </td>
                    <td className="mono">{s.n === 0 ? "n/a" : formatHitRate(s.hit_rate)}</td>
                    <td className="mono">{s.n === 0 ? "n/a" : formatExcess(s.mean_excess_pct)}</td>
                    <td className="mono">{s.n === 0 ? "n/a" : formatExcess(s.median_excess_pct)}</td>
                    <td className="mono">{s.worst === null ? "n/a" : formatExcess(s.worst.excess_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <section aria-label="Excess return distribution" className="tr__section">
        <h3 className="tr__h3">Excess return distribution at {view.horizon} trading days</h3>
        <div className="tr__charts">
          {sides.map((side) => {
            const dist = data.distributions.find((d) => d.side === side && d.horizon_days === view.horizon);
            return dist === undefined ? null : <HistogramChart key={side} distribution={dist} title={`${side === "buy" ? "Buys" : "Sells"}, ${view.horizon} trading days`} />;
          })}
        </div>
      </section>
      <PicksTable data={data} view={view} update={update} />
    </>
  );
}

const SHORT = (h: number) => `${h}d`;

function PicksTable({ data, view, update }: { data: TrackRecordResponse; view: View; update: (patch: Partial<View>) => void }) {
  const [worst, setWorst] = useState(false);
  const rows = worst ? worstFirst(data.picks, view.horizon) : data.picks;
  const from = data.offset + 1;
  const to = data.offset + data.picks.length;
  return (
    <section aria-label="All picks" className="tr__section">
      <div className="tr__tablehead">
        <h3 className="tr__h3">All picks and what happened next ({worst ? "worst first on this page" : "newest first"})</h3>
        <button type="button" className="btn btn--quiet" aria-pressed={worst} onClick={() => setWorst((w) => !w)}>
          Worst picks first
        </button>
      </div>
      <div className="tr__scroll">
        <table className="table tr__table" aria-label="Past picks and outcomes">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Ticker</th>
              <th scope="col">Side</th>
              <th scope="col">Band</th>
              <th scope="col">Score</th>
              <th scope="col">Conf</th>
              <th scope="col" title="Entry is the next session's open">
                Entry
              </th>
              {HORIZONS.map((h) => (
                <th key={h} scope="col">
                  Excess {SHORT(h)}
                </th>
              ))}
              <th scope="col">Outcome ({SHORT(view.horizon)})</th>
              <th scope="col">Config</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <PickRow key={p.recommendation_id} pick={p} horizon={view.horizon} />
            ))}
          </tbody>
        </table>
      </div>
      <nav className="tr__paging" aria-label="Pages">
        <p className="mono">
          Rows {formatInteger(from)} to {formatInteger(to)} of {formatInteger(data.picks_total)}
        </p>
        <Button label="Previous page" disabled={data.offset === 0} onClick={() => update({ offset: Math.max(0, data.offset - PAGE_SIZE) })} />
        <Button label="Next page" disabled={to >= data.picks_total} onClick={() => update({ offset: data.offset + PAGE_SIZE })} />
      </nav>
    </section>
  );
}

/** Every row, hit or miss, gets the same markup and the same classes. */
function PickRow({ pick, horizon }: { pick: TrackRecordPick; horizon: number }) {
  return (
    <tr className="tr__row">
      <td className="mono">{pick.date}</td>
      <td>
        <Link to={`/ticker/${pick.ticker}`} className="mono tr__ticker">
          {pick.ticker}
        </Link>
      </td>
      <td>
        <Badge kind={pick.side} label={pick.side === "buy" ? "Buy" : "Sell"} />
      </td>
      <td>
        <BandBadge band={pick.band} />
      </td>
      <td className="mono">{formatScore(pick.display_score)}</td>
      <td className="mono">{formatInteger(pick.confidence)}</td>
      <td className="mono">{formatPrice(pick.entry_price)}</td>
      {HORIZONS.map((h) => {
        const o = pick.outcomes[String(h)];
        return (
          <td key={h} className="mono">
            {o === null || o === undefined ? "Pending" : formatExcess(o.excess_pct)}
          </td>
        );
      })}
      <td>
        <OutcomeBadge result={resultAt(pick, horizon)} />
      </td>
      <td className="mono">{shortHash(pick.config_hash)}</td>
    </tr>
  );
}
