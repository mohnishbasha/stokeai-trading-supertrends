// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId } from "react";
import type { TrackRecordDistribution } from "../lib/api/types";
import { formatInteger } from "../lib/format";
import { binLabel, binTick } from "../lib/trackRecord";

const BAR = 28;
const GAP = 4;
const HEIGHT = 120;
const TOP = 16;
const AXIS = 22;

type Props = { distribution: TrackRecordDistribution; title: string };

/**
 * Excess-return histogram (FR-709) as SVG with the count printed above every bar. A hidden
 * table repeats the bins for assistive technology. The zero line is labelled, so meaning never
 * rests on color.
 */
export function HistogramChart({ distribution, title }: Props) {
  const captionId = useId();
  const bins = distribution.bins;
  const total = bins.reduce((sum, b) => sum + b.count, 0);
  if (total === 0) {
    return (
      <figure className="histogram">
        <figcaption id={captionId}>{title}</figcaption>
        <p className="histogram__empty">No outcomes at this horizon yet. n = 0.</p>
      </figure>
    );
  }
  const max = Math.max(...bins.map((b) => b.count), 1);
  const width = bins.length * (BAR + GAP) + GAP;
  const zeroIndex = bins.findIndex((b) => b.from_pct === 0);
  const zeroX = zeroIndex < 0 ? null : GAP / 2 + zeroIndex * (BAR + GAP);
  return (
    <figure className="histogram" aria-labelledby={captionId}>
      <figcaption id={captionId}>{title}</figcaption>
      <svg viewBox={`0 0 ${width} ${TOP + HEIGHT + AXIS}`} className="histogram__svg" role="img" aria-label={`${title}. n = ${formatInteger(total)}. Counts are listed in the table below.`}>
        {bins.map((bin, i) => {
          const h = Math.round((bin.count / max) * HEIGHT);
          const x = GAP + i * (BAR + GAP);
          return (
            <g key={`${bin.from_pct}:${bin.to_pct}`}>
              <rect className="histogram__bar" x={x} y={TOP + HEIGHT - h} width={BAR} height={h} />
              <text className="histogram__count" x={x + BAR / 2} y={TOP + HEIGHT - h - 3} textAnchor="middle">
                {bin.count}
              </text>
              <text className="histogram__tick" x={x + BAR / 2} y={TOP + HEIGHT + 14} textAnchor="middle">
                {binTick(bin)}
              </text>
            </g>
          );
        })}
        {zeroX === null ? null : (
          <line className="histogram__zero" x1={zeroX} x2={zeroX} y1={TOP - 4} y2={TOP + HEIGHT} strokeDasharray="3 2" />
        )}
      </svg>
      <p className="histogram__axis">Excess return versus SPY, percentage points. The dashed line marks zero.</p>
      <table className="sr-only">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">Excess return</th>
            <th scope="col">Picks</th>
          </tr>
        </thead>
        <tbody>
          {bins.map((bin) => (
            <tr key={`${bin.from_pct}:${bin.to_pct}`}>
              <th scope="row">{binLabel(bin)}</th>
              <td>{formatInteger(bin.count)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
