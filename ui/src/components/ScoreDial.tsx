// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { needleAngle } from "../lib/dial";
import { formatScore } from "../lib/format";
import { Glyph } from "./Glyph";
import { Skeleton } from "./Skeleton";

const CX = 80;
const CY = 80;
const R_OUT = 72;
const R_IN = 58;
const TICKS = [20, 35, 50, 65, 80];

function point(value: number, radius: number): [number, number] {
  const rad = (needleAngle(value) * Math.PI) / 180;
  return [CX + radius * Math.sin(rad), CY - radius * Math.cos(rad)];
}

function fmt(n: number): string {
  return n.toFixed(2);
}

/** An annular sector between two score values. */
function sector(from: number, to: number): string {
  const [ax, ay] = point(from, R_OUT);
  const [bx, by] = point(to, R_OUT);
  const [cx, cy] = point(to, R_IN);
  const [dx, dy] = point(from, R_IN);
  return [
    `M ${fmt(ax)} ${fmt(ay)}`,
    `A ${R_OUT} ${R_OUT} 0 0 1 ${fmt(bx)} ${fmt(by)}`,
    `L ${fmt(cx)} ${fmt(cy)}`,
    `A ${R_IN} ${R_IN} 0 0 0 ${fmt(dx)} ${fmt(dy)}`,
    "Z",
  ].join(" ");
}

type Props = {
  score: number | null | undefined;
  band: string | null | undefined;
  size?: "default" | "compact";
  loading?: boolean;
};

/** DESIGN C-04. The needle is the only accent shape; the thirds carry a shape and a word. */
export function ScoreDial({ score, band, size = "default", loading = false }: Props) {
  const className = size === "compact" ? "dial dial--compact" : "dial";
  if (loading) {
    return (
      <div className={className} aria-busy="true">
        <Skeleton shape="dial" />
      </div>
    );
  }
  const hasScore = typeof score === "number" && Number.isFinite(score);
  const hasBand = band !== null && band !== undefined && band !== "";
  const label = hasScore
    ? `Score ${formatScore(score)} out of 100${hasBand ? `, band ${band}` : ""}`
    : "Score unavailable";
  return (
    <div className={className} role="img" aria-label={label}>
      <svg className="dial__svg" viewBox="0 0 160 88" aria-hidden="true" focusable="false">
        <path className="dial__third dial__third--sell" d={sector(0, 100 / 3)} />
        <path className="dial__third dial__third--mid" d={sector(100 / 3, 200 / 3)} />
        <path className="dial__third dial__third--buy" d={sector(200 / 3, 100)} />
        {TICKS.map((t) => {
          const [x1, y1] = point(t, R_IN - 2);
          const [x2, y2] = point(t, R_OUT + 2);
          return <line key={t} className="dial__tick" x1={fmt(x1)} y1={fmt(y1)} x2={fmt(x2)} y2={fmt(y2)} />;
        })}
        <text className="dial__scale" x={CX - R_OUT} y={CY + 7} textAnchor="middle">
          0
        </text>
        <text className="dial__scale" x={CX} y={CY - R_OUT - 4} textAnchor="middle">
          50
        </text>
        <text className="dial__scale" x={CX + R_OUT} y={CY + 7} textAnchor="middle">
          100
        </text>
        {hasScore ? (
          <>
            <line
              className="dial__needle"
              x1={CX}
              y1={CY}
              x2={CX}
              y2={CY - R_OUT + 4}
              style={{ transform: `rotate(${needleAngle(score)}deg)` }}
            />
            <circle className="dial__hub" cx={CX} cy={CY} r={3} />
          </>
        ) : null}
      </svg>
      <div className="dial__sides" aria-hidden="true">
        <span className="dial__side dial__side--sell">
          <Glyph shape="down" />
          Sell
        </span>
        <span className="dial__side dial__side--buy">
          <Glyph shape="up" />
          Buy
        </span>
      </div>
      <p className="dial__value mono">{hasScore ? formatScore(score) : "Score unavailable"}</p>
      {hasScore && hasBand ? <p className="dial__band">{band}</p> : null}
    </div>
  );
}
