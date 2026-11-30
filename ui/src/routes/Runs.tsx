// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useRuns, useTriggerRun } from "../lib/api/hooks";
import { formatDuration } from "../lib/format";
import { useUiStore } from "../store/ui";
import { Page } from "./page";

export const RUN_NOW_NO_TOKEN = "Set an API token in Settings to start a run.";

export function Runs() {
  const query = useRuns();
  const trigger = useTriggerRun();
  const token = useUiStore((s) => s.token);
  const data = query.data;
  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Loading runs" />;
  } else if (query.isError) {
    body = <ErrorState title="Could not load runs" {...errorView(query.error)} onRetry={() => void query.refetch()} retrying={query.isFetching} />;
  } else if (data === undefined) {
    body = null;
  } else if (data.items.length === 0) {
    body = <EmptyState title="No runs yet" body="The first daily run starts after the market close." />;
  } else {
    body = (
      <table aria-label="Runs" className="table">
        <thead>
          <tr>
            <th scope="col">Trade date</th>
            <th scope="col">State</th>
            <th scope="col">Trigger</th>
            <th scope="col">Duration</th>
          </tr>
        </thead>
        <tbody>
          {data.items.map((run) => (
            <tr key={run.id}>
              <td className="mono">{run.trade_date}</td>
              <td>{run.state}</td>
              <td>{run.trigger}</td>
              <td className="mono">{formatDuration(run.duration_seconds)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <Page title="Runs">
      <Button
        label="Run now"
        variant="primary"
        disabled={token === null}
        disabledReason={RUN_NOW_NO_TOKEN}
        loading={trigger.isPending}
        loadingLabel="Starting run"
        onClick={() => trigger.mutate({})}
      />
      {body}
      <Disclaimer variant="short" />
    </Page>
  );
}
