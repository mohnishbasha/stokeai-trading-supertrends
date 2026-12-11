// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { formatScore } from "../lib/format";
import { Glyph } from "./Glyph";

type Props = {
  score: number | null | undefined;
  band: string | null | undefined;
};

/**
 * DESIGN C-04 (slim variant for the pick card). A 0 to 100 track split into sell, middle and
 * buy thirds with a marker at the score. The value and band are announced as one image label,
 * the same wording as the ScoreDial; the end words carry a shape so nothing depends on color.
 */
export function ScoreBar({ score, band }: Props) {
  const hasScore = typeof score === "number" && Number.isFinite(score);
  const hasBand = band !== null && band !== undefined && band !== "";
  const label = hasScore ? `Score ${formatScore(score)} out of 100${hasBand ? `, band ${band}` : ""}` : "Score unavailable";
  const at = hasScore ? Math.min(100, Math.max(0, score)) : null;
  return (
    <div className="score-bar" role="img" aria-label={label}>
      <span className="score-bar__track" aria-hidden="true">
        <span className="score-bar__third score-bar__third--sell" />
        <span className="score-bar__third score-bar__third--mid" />
        <span className="score-bar__third score-bar__third--buy" />
        {at === null ? null : <span className="score-bar__marker" style={{ left: `${at}%` }} />}
      </span>
      <span className="score-bar__ends" aria-hidden="true">
        <span>
          <Glyph shape="down" size={10} /> Sell
        </span>
        <span>
          Buy <Glyph shape="up" size={10} />
        </span>
      </span>
    </div>
  );
}
