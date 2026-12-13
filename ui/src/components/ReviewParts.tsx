// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
export function ReviewConcerns({ concerns }: { concerns: readonly string[] }) {
  if (concerns.length === 0) return null;
  return (
    <ul className="review__concerns" aria-label="Concerns">
      {concerns.map((c) => (
        <li key={c}>{c}</li>
      ))}
    </ul>
  );
}

/** Muted attribution line: "Model: x · 2026-11-13". */
export function ReviewMeta({ model, createdAt }: { model: string; createdAt: string }) {
  return <p className="review__meta">{`Model: ${model} · ${createdAt.slice(0, 10)}`}</p>;
}
