// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { formatPrice } from "../lib/format";

/**
 * The Entry cell of the trade tables (FR-1523). A filled trade shows its average fill. A trade not
 * filled yet shows its limit as a ceiling ("≤"), because a buy limit above the market fills at the
 * market price and only caps a gap up; it is not the price paid.
 */
export function EntryPrice({
  side,
  fill,
  limit,
}: {
  side: string;
  fill: number | null | undefined;
  limit: number | null | undefined;
}) {
  if (fill !== null && fill !== undefined) return <>{formatPrice(fill)}</>;
  if (limit === null || limit === undefined) return <>{formatPrice(null)}</>;
  return (
    <>
      {side === "sell" ? "≥" : "≤"} {formatPrice(limit)}
      <span className="trades__sub"> (limit, not filled)</span>
    </>
  );
}
