// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Glyph } from "../components/Glyph";
import { formatClock, RUN_STEPS } from "../lib/runSteps";
import "../styles/runs-settings.css";

type Props = {
  runId: string;
  tradeDate: string;
  state: string;
  /** Epoch milliseconds of the last successful poll, or 0 when none succeeded. */
  updatedAt: number;
  lostContact: boolean;
};

/** Active run progress (DESIGN 9.5). The current step carries aria-current. */
export function RunStepper({ runId, tradeDate, state, updatedAt, lostContact }: Props) {
  const index = RUN_STEPS.indexOf(state);
  return (
    <section className="card" aria-label="Active run">
      <p>
        Active run <span className="mono">{runId}</span>. Trade date {tradeDate}
      </p>
      <ol className="stepper">
        {RUN_STEPS.map((step, i) => {
          const kind = i < index ? "done" : i === index ? "current" : "todo";
          return (
            <li key={step} className={`stepper__step stepper__step--${kind}`}>
              <Glyph shape={kind === "done" ? "square" : kind === "current" ? "triangle" : "circle"} />{" "}
              <span aria-current={kind === "current" ? "step" : undefined}>{step}</span>
              {kind === "current" ? <span className="sr-only"> (current step)</span> : null}
            </li>
          );
        })}
      </ol>
      <p className="runs__notice">Polling for updates.</p>
      {lostContact ? (
        <p className="runs__notice runs__notice--warn" role="status">
          <Glyph shape="warn" />{" "}
          <span>Lost contact with the run status. The run may still be going. Retrying.</span>
        </p>
      ) : null}
      {updatedAt > 0 ? (
        <p className="runs__notice">Last updated {formatClock(new Date(updatedAt).toISOString(), true)}</p>
      ) : null}
    </section>
  );
}
