// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { eventRiskText } from "../lib/regime";
import { Glyph } from "./Glyph";

/** DESIGN C-21 FlagChip for `event_risk`; the earnings distance is shown when it is known. */
export function EventRiskFlag({ days }: { days?: number | null | undefined }) {
  return (
    <span className="flag flag--event">
      <Glyph shape="warn" />
      <span>{eventRiskText(days)}</span>
    </span>
  );
}
