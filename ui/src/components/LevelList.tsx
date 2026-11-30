// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactNode } from "react";
import { formatPercent, formatPrice } from "../lib/format";
import { Skeleton } from "./Skeleton";

type Num = number | null | undefined;

type Props = {
  invalidation?: { level: Num; rule: string | null | undefined } | null | undefined;
  expected1dMove?: Num;
  nextTarget?: Num;
  resistance?: readonly number[] | null | undefined;
  support?: readonly number[] | null | undefined;
  fib?: Readonly<Record<string, number | null>> | null | undefined;
  cloud3450?: readonly Num[] | null | undefined;
  loading?: boolean;
};

function isNum(v: Num): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function list(values: readonly number[] | null | undefined): string | null {
  const known = (values ?? []).filter((v) => Number.isFinite(v));
  return known.length > 0 ? known.map((v) => formatPrice(v)).join(", ") : null;
}

/** DESIGN C-07. Invalidation first; groups without data are omitted, never shown as zero. */
export function LevelList({ invalidation, expected1dMove, nextTarget, resistance, support, fib, cloud3450, loading = false }: Props) {
  if (loading) {
    return (
      <div className="levels" aria-busy="true">
        <Skeleton shape="line" />
        <Skeleton shape="line" />
        <Skeleton shape="line" />
      </div>
    );
  }
  const rows: Array<{ key: string; term: string; value: ReactNode }> = [];
  if (invalidation !== null && invalidation !== undefined && isNum(invalidation.level)) {
    const rule = invalidation.rule ?? "";
    rows.push({
      key: "invalidation",
      term: "Invalidation",
      value: rule === "" ? formatPrice(invalidation.level) : `${formatPrice(invalidation.level)}: ${rule}`,
    });
  }
  if (isNum(expected1dMove)) {
    rows.push({
      key: "move",
      term: "Expected 1-day move",
      value: `plus or minus ${formatPrice(expected1dMove)} (14-day ATR, an estimate from recent volatility, not a forecast)`,
    });
  }
  if (isNum(nextTarget)) rows.push({ key: "target", term: "Next target", value: formatPrice(nextTarget) });
  const res = list(resistance);
  if (res !== null) rows.push({ key: "resistance", term: "Resistance", value: res });
  const sup = list(support);
  if (sup !== null) rows.push({ key: "support", term: "Support", value: sup });
  const fibs = Object.entries(fib ?? {})
    .filter((entry): entry is [string, number] => isNum(entry[1]))
    .sort((a, b) => Number.parseFloat(a[0]) - Number.parseFloat(b[0]));
  for (const [ratio, price] of fibs) {
    rows.push({ key: `fib-${ratio}`, term: `Fib ${formatPercent(Number.parseFloat(ratio))}`, value: formatPrice(price) });
  }
  const [bottom, top] = cloud3450 ?? [];
  if (isNum(bottom) && isNum(top)) {
    rows.push({ key: "cloud", term: "34/50 cloud", value: `${formatPrice(bottom)} to ${formatPrice(top)}` });
  }

  if (rows.length === 0) return <p className="levels levels--empty">No key levels computed</p>;
  return (
    <dl className="levels">
      {rows.map((row) => (
        <div key={row.key} className={`levels__row levels__row--${row.key}`}>
          <dt>{row.term}</dt>
          <dd className="mono">{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}
