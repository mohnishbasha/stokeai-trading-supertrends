// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Skeleton } from "../components/Skeleton";
import { useRun } from "../lib/api/hooks";
import { formatClock } from "../lib/runSteps";
import { RunReviews } from "./RunReviews";
import "../styles/runs-settings.css";

/** Expanded run detail: exclusions with reasons, timings, superseding run, config hash. */
export function RunDetailPanel({ id }: { id: string }) {
  const query = useRun(id);
  if (query.isPending) return <Skeleton shape="block" height="4rem" label="Loading run details" />;
  if (query.isError || query.data === undefined) return <p>Could not load run details.</p>;
  const run = query.data;
  const excluded = run.summary.excluded ?? [];
  return (
    <div>
      {excluded.length === 0 ? (
        <p>No tickers were excluded.</p>
      ) : (
        <>
          <p>Excluded in this run ({excluded.length}):</p>
          <ul className="runs__list">
            {excluded.map((e) => (
              <li key={e.ticker}>
                {e.ticker}: {e.reason}
              </li>
            ))}
          </ul>
        </>
      )}
      <p>
        Config hash <code className="mono">{run.config_hash}</code>
      </p>
      {run.superseded_by !== null ? <p>Superseded by {run.superseded_by}</p> : null}
      {run.transitions.length > 0 ? (
        <ul className="runs__list" aria-label="Step timings">
          {run.transitions.map((t) => (
            <li key={t.seq}>
              {t.from ?? "start"} to {t.to} at {formatClock(t.at, true)}
            </li>
          ))}
        </ul>
      ) : null}
      <RunReviews id={id} />
    </div>
  );
}
