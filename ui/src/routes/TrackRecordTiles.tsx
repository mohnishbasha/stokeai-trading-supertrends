// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { BacktestStatTile } from "../components/BacktestFigures";
import { StatTile } from "../components/StatTile";
import type { TrackRecordStat } from "../lib/api/types";
import { formatDate } from "../lib/format";
import { findStat, formatExcess, formatHitRate, HIT_DEFINITION, type SideName } from "../lib/trackRecord";

const SIDE_LABEL: Record<SideName, string> = { buy: "Buys", sell: "Sells" };

type Props = {
  stats: readonly TrackRecordStat[];
  side: SideName;
  horizon: number;
  /** Backtest tiles use the labeled tile that always prints "Hypothetical". */
  hypothetical?: boolean;
};

/** The four tiles of one side at one horizon: hit rate, mean, median, worst pick. */
export function SideTiles({ stats, side, horizon, hypothetical = false }: Props) {
  const stat = findStat(stats, side, horizon);
  const Tile = hypothetical ? BacktestStatTile : StatTile;
  const n = stat?.n ?? 0;
  const small = stat?.small_sample ?? true;
  const base = { n, small };
  const worst = stat?.worst ?? null;
  return (
    <section className="tr__side" aria-label={`${SIDE_LABEL[side]} at ${horizon} trading days`}>
      <h3 className="tr__h3">
        {SIDE_LABEL[side]} at {horizon} trading days, versus SPY{hypothetical ? " (hypothetical)" : ""}
      </h3>
      <div className="tr__tiles">
        <Tile {...base} label="Hit rate" value={formatHitRate(stat?.hit_rate)} hint={HIT_DEFINITION} />
        <Tile {...base} label="Mean excess" value={formatExcess(stat?.mean_excess_pct)} hint="Average return minus SPY over the same sessions." />
        <Tile {...base} label="Median excess" value={formatExcess(stat?.median_excess_pct)} hint="Middle return minus SPY over the same sessions." />
        <Tile
          {...base}
          label="Worst pick"
          value={formatExcess(worst?.excess_pct)}
          hint={side === "buy" ? "The lowest excess return." : "The highest excess return, which is the worst result for a sell."}
        >
          {worst === null ? null : (
            <p className="tr__worst">
              {hypothetical ? (
                <span className="mono">{worst.ticker}</span>
              ) : (
                <Link to={`/ticker/${worst.ticker}`} className="mono">
                  {worst.ticker}
                </Link>
              )}{" "}
              <span className="mono">{formatDate(worst.date)}</span>
            </p>
          )}
        </Tile>
      </div>
    </section>
  );
}
