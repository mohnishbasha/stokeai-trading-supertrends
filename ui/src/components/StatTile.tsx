// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactNode } from "react";
import { formatInteger } from "../lib/format";
import { Badge } from "./Badge";

export const SMALL_SAMPLE_HINT = "Fewer than 20 samples. Treat this number as anecdotal.";

type Props = {
  label: string;
  /** Already formatted; "n/a" when n is 0 (never "0.0%"). */
  value: string;
  n: number;
  small: boolean;
  /** A hint that defines the statistic (title tooltip, also readable text for screen readers). */
  hint?: string;
  hypothetical?: boolean;
  children?: ReactNode;
};

/** DESIGN C-35: one statistic with its sample size beside it. */
export function StatTile({ label, value, n, small, hint, hypothetical = false, children }: Props) {
  return (
    <div className={small ? "stat-tile stat-tile--small" : "stat-tile"} title={hint}>
      <p className="stat-tile__label">{label}</p>
      <p className="stat-tile__value mono">{n === 0 ? "n/a" : value}</p>
      <p className="stat-tile__n mono">n = {formatInteger(n)}</p>
      {small ? <Badge kind="warn" label="Small sample" /> : null}
      {small ? <span className="sr-only"> {SMALL_SAMPLE_HINT}</span> : null}
      {hypothetical ? <HypotheticalTag /> : null}
      {children}
    </div>
  );
}

/** The word on every backtest figure. Text, never color alone. */
export function HypotheticalTag() {
  return <p className="hypo-tag">Hypothetical</p>;
}
