// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId } from "react";
import type { BacktestDetailResponse } from "../lib/api/types";
import { formatDate, formatPrice } from "../lib/format";

type Point = BacktestDetailResponse["equity_curve"][number];

const W = 600;
const H = 180;
const PAD = 8;

function path(points: readonly Point[], key: "strategy" | "benchmark", lo: number, hi: number): string {
  const span = hi - lo || 1;
  const last = Math.max(points.length - 1, 1);
  return points
    .map((p, i) => {
      const x = PAD + (i / last) * (W - 2 * PAD);
      const y = H - PAD - ((p[key] - lo) / span) * (H - 2 * PAD);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ");
}

/** Hypothetical equity curve: strategy solid, SPY dashed, both named in a legend. */
export function EquityCurve({ points, title }: { points: readonly Point[]; title: string }) {
  const captionId = useId();
  if (points.length === 0) {
    return (
      <figure className="equity">
        <figcaption id={captionId}>{title}</figcaption>
        <p className="histogram__empty">No equity curve was stored for this backtest. n = 0.</p>
      </figure>
    );
  }
  const values = points.flatMap((p) => [p.strategy, p.benchmark]);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const first = points[0] as Point;
  const last = points[points.length - 1] as Point;
  return (
    <figure className="equity" aria-labelledby={captionId}>
      <figcaption id={captionId}>{title}</figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="equity__svg"
        role="img"
        aria-label={`${title}. Strategy ends at ${formatPrice(last.strategy)} and SPY at ${formatPrice(last.benchmark)}, both from 100.`}
      >
        <path d={path(points, "benchmark", lo, hi)} className="equity__line equity__line--benchmark" strokeDasharray="6 4" fill="none" />
        <path d={path(points, "strategy", lo, hi)} className="equity__line equity__line--strategy" fill="none" />
      </svg>
      <ul className="equity__legend">
        <li>
          <span className="equity__swatch equity__swatch--strategy" aria-hidden="true" /> Strategy (solid): {formatPrice(last.strategy)}
        </li>
        <li>
          <span className="equity__swatch equity__swatch--benchmark" aria-hidden="true" /> SPY (dashed): {formatPrice(last.benchmark)}
        </li>
        <li>
          {formatDate(first.date)} to {formatDate(last.date)}
        </li>
      </ul>
    </figure>
  );
}
