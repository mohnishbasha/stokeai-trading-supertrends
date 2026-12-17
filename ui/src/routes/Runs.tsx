// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useId, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Glyph } from "../components/Glyph";
import { Skeleton } from "../components/Skeleton";
import { ApiError, errorView } from "../lib/api/client";
import { useRun, useRuns, useStatus, useTriggerRun } from "../lib/api/hooks";
import type { RunListItem } from "../lib/api/types";
import { formatDuration, pluralize } from "../lib/format";
import { useRunPolling } from "../lib/runPolling";
import { formatClock } from "../lib/runSteps";
import { ACTIVE_RUN_STATES, deriveStaleness } from "../lib/staleness";
import { StaleBanner } from "../components/StaleBanner";
import { toast } from "../store/toast";
import { useUiStore } from "../store/ui";
import "../styles/runs-settings.css";
import { RunDetailPanel } from "./RunDetailPanel";
import { RunStepper } from "./RunStepper";
import { Page } from "./page";

export const RUN_IN_PROGRESS = "A run is already in progress";
export const RUN_STATUS_CHECKING = "Checking run status";
export const RUN_STATUS_UNKNOWN = "Run status unknown";

type Tracked = { id: string; tradeDate: string };

function picksText(picks: RunListItem["picks"]): string {
  const buys = picks["buy"] ?? 0;
  const sells = picks["sell"] ?? 0;
  const parts = [buys > 0 ? pluralize(buys, "buy") : null, sells > 0 ? pluralize(sells, "sell") : null].filter(
    (p): p is string => p !== null,
  );
  return parts.length === 0 ? "none" : parts.join(", ");
}

function triggerMessage(error: unknown): string | null {
  if (!(error instanceof ApiError)) return "Could not start the run.";
  if (error.status === 401 || error.status === 403) return "The token was not accepted. Open Settings to enter a valid token.";
  if (error.status === 429) return "Too many run requests. Wait a moment and try again.";
  if (isRunConflict(error)) return null;
  if (isProblem(error, "session-not-complete")) return SESSION_NOT_COMPLETE;
  return error.detail ?? "Could not start the run.";
}

export const SESSION_NOT_COMPLETE =
  "Today's session has not closed yet. A run can start after the 4:00 pm New York close and a short grace period.";

function isProblem(error: ApiError, slug: string): boolean {
  return error.type === `urn:supertrends:problem:${slug}`;
}

/** A 409 that means another run holds the lock; a session that has not closed is explained instead. */
function isRunConflict(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && !isProblem(error, "session-not-complete");
}

/** Shown when Run now is pressed without a token. The token goes to the store and is never rendered. */
function TokenPrompt({ onSubmit }: { onSubmit: (token: string) => void }) {
  const [value, setValue] = useState("");
  const ids = { heading: useId(), input: useId() };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim() === "") return;
    onSubmit(value);
    setValue("");
  };
  return (
    <section className="card" aria-labelledby={ids.heading}>
      <h2 id={ids.heading} className="card__heading">
        API token needed
      </h2>
      <form className="runs__prompt" onSubmit={submit}>
        <p>Starting a run needs an API token. It is kept in memory only and never shown.</p>
        <label htmlFor={ids.input}>API token</label>
        <input
          id={ids.input}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <Button label="Save and run" variant="primary" type="submit" />
        <Link to="/settings">Open Settings</Link>
      </form>
    </section>
  );
}

function FailedRun({ run, onRetry, disabled }: { run: RunListItem; onRetry: () => void; disabled: boolean }) {
  const detail = useRun(run.id).data;
  const step = detail?.transitions.filter((t) => t.to === "failed").at(-1)?.from ?? null;
  return (
    <section className="card" role="alert">
      <p>
        {step === null ? "The run failed." : `The run failed in the ${step} step.`} The previous published result is still the
        latest. Nothing from this run was published.
      </p>
      {detail?.error_detail != null ? <p className="mono">{detail.error_detail}</p> : null}
      <Button label="Try again" onClick={onRetry} disabled={disabled} {...(disabled ? { disabledReason: RUN_IN_PROGRESS } : {})} />
    </section>
  );
}

export function Runs() {
  const query = useRuns();
  const trigger = useTriggerRun();
  const qc = useQueryClient();
  const token = useUiStore((s) => s.token);
  const setToken = useUiStore((s) => s.setToken);
  const [tracked, setTracked] = useState<Tracked | null>(null);
  const [conflict, setConflict] = useState(false);
  const [conflictDetail, setConflictDetail] = useState<string | null>(null);
  const [promptOpen, setPromptOpen] = useState(false);
  const [marketClosed, setMarketClosed] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [handled, setHandled] = useState<string | null>(null);
  const [publishedFor, setPublishedFor] = useState<string | null>(null);

  const items = query.data?.items;
  const listActive = items?.find((r) => ACTIVE_RUN_STATES.has(r.state));
  const activeId = tracked?.id ?? listActive?.id ?? null;
  const poll = useRunPolling(activeId);
  const polled = poll.data;
  const stillActive = activeId !== null && (polled === undefined || ACTIVE_RUN_STATES.has(polled.state));
  const inProgress = stillActive || conflict || trigger.isPending;

  // A run that reached a terminal state: announce it and release the button (state adjusted during
  // render, once per run), then refetch the table.
  const finished = activeId !== null && polled !== undefined && !ACTIVE_RUN_STATES.has(polled.state) ? activeId : null;
  if (finished !== null && finished !== handled) {
    setHandled(finished);
    setPublishedFor(polled?.state === "published" ? polled.trade_date : null);
    setTracked(null);
    setConflict(false);
  }
  useEffect(() => {
    if (handled === null) return;
    void qc.invalidateQueries({ queryKey: ["runs"] });
    void qc.invalidateQueries({ queryKey: ["status"] });
    if (publishedFor !== null) toast(`Run published for ${publishedFor}`);
  }, [handled, publishedFor, qc]);

  const start = () => {
    setMarketClosed(false);
    trigger.mutate(
      {},
      {
        onSuccess: (data) => {
          if (data.state === "queued") {
            setTracked({ id: data.run_id, tradeDate: data.trade_date });
          } else setMarketClosed(true);
        },
        onError: (error) => {
          if (isRunConflict(error)) {
            setConflict(true);
            setConflictDetail(error instanceof ApiError ? error.detail : null);
            void query.refetch();
          }
        },
      },
    );
  };

  const press = () => {
    if (token === null) setPromptOpen(true);
    else start();
  };

  let disabledReason: string | undefined;
  if (query.isPending) disabledReason = RUN_STATUS_CHECKING;
  else if (query.isError && items === undefined) disabledReason = RUN_STATUS_UNKNOWN;
  else if (inProgress) disabledReason = RUN_IN_PROGRESS;

  const status = useStatus();
  const latestPublished = items?.filter((r) => r.state === "published").reduce<string | null>((max, r) => (max === null || r.trade_date > max ? r.trade_date : max), null) ?? null;
  const staleness = deriveStaleness({ showing: latestPublished, status: status.data, failed: false });
  const newest = items?.[0];
  const failed = newest?.state === "failed" ? newest : null;
  const errorText = trigger.isError ? triggerMessage(trigger.error) : null;

  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Loading runs" />;
  } else if (query.isError && items === undefined) {
    body = (
      <ErrorState
        title="Could not load run history"
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (items === undefined) {
    body = null;
  } else if (items.length === 0) {
    body = <EmptyState title="No runs yet" body="Runs are created automatically after the US market close, or you can start one now." />;
  } else {
    body = (
      <table aria-label="Runs" className="table">
        <thead>
          <tr>
            <th scope="col">Trade date</th>
            <th scope="col">State</th>
            <th scope="col">Started</th>
            <th scope="col">Duration</th>
            <th scope="col">Picks</th>
            <th scope="col">Detail</th>
          </tr>
        </thead>
        <tbody>
          {items.map((run) => (
            <Fragment key={run.id}>
              <tr>
                <td className="mono">{run.trade_date}</td>
                <td>
                  <Glyph shape={run.state === "published" ? "square" : run.state === "failed" ? "warn" : "circle"} />{" "}
                  <span>{run.state}</span>
                  {run.superseded_by !== null ? <div>Superseded by {run.superseded_by}</div> : null}
                </td>
                <td className="mono">{formatClock(run.created_at)}</td>
                <td className="mono">{formatDuration(run.duration_seconds)}</td>
                <td>{picksText(run.picks)}</td>
                <td>
                  <button
                    type="button"
                    className="btn btn--quiet"
                    aria-expanded={expanded === run.id}
                    aria-label={`Details for ${run.trade_date}`}
                    onClick={() => setExpanded(expanded === run.id ? null : run.id)}
                  >
                    Details
                  </button>
                </td>
              </tr>
              {expanded === run.id ? (
                <tr className="runs__details-row">
                  <td colSpan={6}>
                    <RunDetailPanel id={run.id} />
                  </td>
                </tr>
              ) : null}
            </Fragment>
          ))}
        </tbody>
      </table>
    );
  }

  return (
    <Page title="Runs">
      {staleness.kind === "behind" ? <StaleBanner staleness={staleness} /> : null}
      <div className="runs__head">
        <Button
          label="Run now"
          variant="primary"
          disabled={disabledReason !== undefined}
          {...(disabledReason !== undefined ? { disabledReason } : {})}
          loading={trigger.isPending}
          loadingLabel="Starting run"
          onClick={press}
        />
      </div>
      {promptOpen && token === null ? (
        <TokenPrompt
          onSubmit={(value) => {
            setToken(value);
            setPromptOpen(false);
            start();
          }}
        />
      ) : null}
      {errorText !== null ? <p className="runs__notice runs__notice--warn">{errorText}</p> : null}
      {marketClosed ? <p className="runs__notice">The market is closed, so there is no session to run.</p> : null}
      {conflict && !stillActive && conflictDetail !== null ? <p className="runs__notice">{conflictDetail}</p> : null}
      {stillActive && activeId !== null ? (
        <RunStepper
          runId={activeId}
          tradeDate={tracked?.tradeDate ?? polled?.trade_date ?? listActive?.trade_date ?? ""}
          state={polled?.state ?? listActive?.state ?? "queued"}
          updatedAt={poll.dataUpdatedAt}
          lostContact={poll.isError}
        />
      ) : null}
      {failed !== null && !stillActive ? <FailedRun run={failed} onRetry={press} disabled={inProgress} /> : null}
      {body}
      <Disclaimer variant="short" />
    </Page>
  );
}
