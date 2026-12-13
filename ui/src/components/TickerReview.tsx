// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useTickerReview } from "../lib/api/hooks";
import { ReviewConcerns, ReviewMeta } from "./ReviewParts";
import { STANCE_LABEL } from "../lib/reviews";

/** Advisory model review of one ticker (ADR-138). Optional: any failure renders nothing. */
export function TickerReview({ symbol }: { symbol: string }) {
  const query = useTickerReview(symbol);
  const data = query.data;
  if (data === undefined) return null;
  const review = data.review;
  if (review === null && !data.enabled) return null;
  return (
    <section aria-label="AI review (advisory)" className="card review">
      <h2>AI review (advisory)</h2>
      <p className="review__advisory">{data.advisory}</p>
      {review === null ? (
        <p className="review__meta">No AI review yet.</p>
      ) : (
        <>
          <p className="review__stance">{STANCE_LABEL[review.stance]}</p>
          <p>{review.summary}</p>
          <ReviewConcerns concerns={review.concerns} />
          <ReviewMeta model={review.model} createdAt={review.created_at} />
        </>
      )}
    </section>
  );
}
