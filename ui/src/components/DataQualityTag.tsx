// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId } from "react";
import type { BarsLevel, OrderFlowLevel } from "../lib/quality";
import { Glyph, type Shape } from "./Glyph";
import { Skeleton } from "./Skeleton";


type Props =
  | { kind: "order_flow"; level: OrderFlowLevel; loading?: boolean }
  | { kind: "bars"; level: BarsLevel; loading?: boolean };

const ESTIMATE_NOTE =
  "Buy and sell volume is an estimate derived from bar data. Super Trends does not see the real order book.";

type Copy = { text: string; shape: Shape; tone: "ok" | "warn"; tip: string };

const ORDER_FLOW: Record<OrderFlowLevel, Copy> = {
  intraday: {
    text: "Estimated order flow: intraday",
    shape: "circle",
    tone: "ok",
    tip: ESTIMATE_NOTE,
  },
  daily_estimate: {
    text: "Estimated order flow: daily estimate",
    shape: "triangle",
    tone: "warn",
    tip: `Intraday bars were not available for enough sessions. The estimate uses daily bars and its weight is multiplied by 0.6. ${ESTIMATE_NOTE}`,
  },
  trades: {
    text: "Estimated order flow: trades",
    shape: "circle",
    tone: "ok",
    tip: ESTIMATE_NOTE,
  },
};

const BARS: Record<BarsLevel, Copy> = {
  ok: { text: "Data: ok", shape: "circle", tone: "ok", tip: "Price history passed every quality check." },
  degraded: {
    text: "Data: degraded",
    shape: "triangle",
    tone: "warn",
    tip: "Some price history failed a quality check, so affected factors count for less.",
  },
  stale: {
    text: "Data: stale",
    shape: "square",
    tone: "warn",
    tip: "The latest bar is older than the last completed session.",
  },
  insufficient_history: {
    text: "Data: insufficient history",
    shape: "square",
    tone: "warn",
    tip: "There is not enough price history to compute every indicator.",
  },
  inconsistent: {
    text: "Data: inconsistent",
    shape: "square",
    tone: "warn",
    tip: "Stored price history mixes sources or has an unexplained jump, so the ticker is not scored.",
  },
};

/** DESIGN C-08. The words "order flow" always come with "estimated". */
export function DataQualityTag(props: Props) {
  const tipId = useId();
  if (props.loading === true) return <Skeleton shape="pill" />;
  const copy = props.kind === "order_flow" ? ORDER_FLOW[props.level] : BARS[props.level];
  return (
    <span className={`dq dq--${copy.tone}`} tabIndex={0} aria-describedby={tipId}>
      <Glyph shape={copy.shape} />
      <span>{copy.text}</span>
      <span role="tooltip" id={tipId} className="dq__tip">
        {copy.tip}
      </span>
    </span>
  );
}
