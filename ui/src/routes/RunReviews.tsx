// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { ReviewConcerns, ReviewMeta } from "../components/ReviewParts";
import { STANCE_LABEL } from "../lib/reviews";
import { useRunReviews } from "../lib/api/hooks";
import "../styles/runs-settings.css";

/** Advisory model review of one run and its picks (ADR-138). Optional: any failure renders nothing. */
export function RunReviews({ id }: { id: string }) {
  const query = useRunReviews(id);
  const data = query.data;
  if (data === undefined) return null;
  const run = data.run_review;
  if (run === null && data.pick_reviews.length === 0 && !data.enabled) return null;
  return (
    <section aria-label="Run review (advisory)" className="review">
      <h3>Run review (advisory)</h3>
      <p className="review__advisory">{data.advisory}</p>
      {run === null ? (
        <p className="review__meta">No AI review yet.</p>
      ) : (
        <>
          <p>{run.summary}</p>
          <ReviewConcerns concerns={run.concerns} />
          <ReviewMeta model={run.model} createdAt={run.created_at} />
        </>
      )}
      {data.pick_reviews.length === 0 ? null : (
        <ul className="review__picks" aria-label="Pick reviews">
          {data.pick_reviews.map((p) => (
            <li key={p.recommendation_id ?? p.symbol}>
              <Link to={`/ticker/${p.symbol}`} className="mono">
                {p.symbol}
              </Link>
              {": "}
              <strong>{STANCE_LABEL[p.stance]}</strong>
              {". "}
              {p.summary}
            </li>
          ))}
        </ul>
      )}
      <p className="review__meta">{data.disclaimer}</p>
    </section>
  );
}
