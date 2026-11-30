// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useMemo, useState } from "react";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { ErrorState } from "../components/ErrorState";
import { errorView } from "../lib/api/client";
import { useScoringConfig } from "../lib/api/hooks";
import { redactConfig, splitMatches } from "../lib/configView";
import "../styles/runs-settings.css";

/** Read-only active scoring config: version, hash, searchable text. Secret-looking keys are removed. */
export function ConfigSection() {
  const config = useScoringConfig();
  const [query, setQuery] = useState("");
  const [copied, setCopied] = useState(false);
  const searchId = useId();
  const data = config.data;
  const view = useMemo(() => (data === undefined ? null : redactConfig(data.document)), [data]);

  const copy = () => {
    if (data === undefined) return;
    void navigator.clipboard?.writeText(data.hash).then(() => setCopied(true));
  };

  let body;
  if (config.isError && data === undefined) {
    body = (
      <ErrorState
        title="Could not load the scoring config"
        {...errorView(config.error)}
        onRetry={() => void config.refetch()}
        retrying={config.isFetching}
      />
    );
  } else if (data === undefined || view === null) {
    body = null;
  } else {
    body = (
      <>
        <div className="config__meta">
          <span>Version {data.version}</span>
          <span>
            Hash <code className="mono">{data.hash}</code>
          </span>
          <Button label="Copy hash" onClick={copy} />
          {copied ? <span role="status">Hash copied</span> : null}
        </div>
        <p>Edit config/scoring.yaml and re-run to change.</p>
        {view.hidden > 0 ? <p>Fields that look like secrets are hidden.</p> : null}
        <label htmlFor={searchId}>Search config</label>
        <input
          id={searchId}
          type="search"
          className="config__search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <pre className="config__text mono" tabIndex={0} aria-label="Scoring config text">
          {splitMatches(view.text, query).map((part, i) => (part.match ? <mark key={i}>{part.text}</mark> : part.text))}
        </pre>
      </>
    );
  }
  return (
    <Card heading="Scoring config (read only)" loading={config.isPending} skeletonHeight="10rem">
      {body}
    </Card>
  );
}
