// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { bandSide, type Lean } from "../lib/bands";
import { Glyph, type Shape } from "./Glyph";
import { Skeleton } from "./Skeleton";

export type BadgeKind = "buy" | "sell" | "neutral" | "info" | "warn";

const SHAPE: Record<BadgeKind, Shape> = {
  buy: "up",
  sell: "down",
  neutral: "bar",
  info: "info",
  warn: "warn",
};

/** Buy, sell and neutral always show their shape so direction never depends on color. */
const SHAPE_REQUIRED: ReadonlySet<BadgeKind> = new Set(["buy", "sell", "neutral"]);

type Props = {
  kind: BadgeKind;
  label: string;
  showShape?: boolean;
  lean?: Lean | undefined;
  loading?: boolean;
};

export function Badge({ kind, label, showShape = true, lean, loading = false }: Props) {
  if (loading) return <Skeleton shape="pill" />;
  const shape = showShape || SHAPE_REQUIRED.has(kind);
  return (
    <span className={`badge badge--${kind}`}>
      {shape ? <Glyph shape={SHAPE[kind]} /> : null}
      {kind === "neutral" && lean !== undefined ? <Glyph shape={`chevron-${lean}`} /> : null}
      <span>{label}</span>
    </span>
  );
}

/** A Badge for a band name from the API. */
export function BandBadge({ band }: { band: string | null | undefined }) {
  if (band === null || band === undefined || band === "") {
    return <Badge kind="neutral" label="No band" />;
  }
  const { side, lean } = bandSide(band);
  return <Badge kind={side} label={band} lean={lean} />;
}
