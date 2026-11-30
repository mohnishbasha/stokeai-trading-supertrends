// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { regimeLabel } from "../lib/regime";
import { Glyph } from "./Glyph";

/** A ticker regime chip: trending, ranging or transitional. Word plus shape, never color alone. */
export function RegimeBadge({ regime }: { regime: string | null | undefined }) {
  const label = regimeLabel(regime);
  if (label === "") return null;
  return (
    <span className="chip regime-badge" data-regime={regime}>
      <Glyph shape={regime === "trending" ? "up" : regime === "ranging" ? "bar" : "info"} />
      <span>{label}</span>
    </span>
  );
}
