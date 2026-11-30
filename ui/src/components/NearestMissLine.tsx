// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { formatScore } from "../lib/format";

type Props = {
  side: "buy" | "sell";
  count: number;
  max: number;
  nearest: { ticker: string; display_score: number; reason: string } | null | undefined;
};

/** DESIGN C-22. Only rendered when a side has fewer picks than its maximum; never pads the list. */
export function NearestMissLine({ side, count, max, nearest }: Props) {
  if (count >= max) return null;
  const plural = side === "buy" ? "buys" : "sells";
  const lead = count === 0 ? `No qualifying ${plural} today.` : `No more qualifying ${plural} today. Showing ${count} of ${max}.`;
  return (
    <div className="nearest-miss">
      <p>{lead}</p>
      {nearest === null || nearest === undefined ? (
        <p>No candidate came close. Every ticker on the watchlist was excluded or scored far from the threshold.</p>
      ) : (
        <p>
          Nearest candidate: <Link to={`/ticker/${nearest.ticker}`}>{nearest.ticker}</Link>, score{" "}
          {formatScore(nearest.display_score)}. Reason: {nearest.reason}.
        </p>
      )}
    </div>
  );
}
