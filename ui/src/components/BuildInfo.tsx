// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useStatus } from "../lib/api/hooks";
import { APP_VERSION } from "../lib/appInfo";
import { formatDate } from "../lib/format";

/** "2026-12-13 15:04 UTC" from an ISO timestamp. */
function utcMinute(iso: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(new Date(iso).toISOString());
  return match ? `${match[1]} ${match[2]} UTC` : iso;
}

/**
 * Header version and deploy date, next to the theme toggle (DESIGN C-13).
 * Shows the bundle's version at once; the server's version, commit and deploy time join when
 * /status answers, and the date is left out when the deploy did not record one.
 */
export function BuildInfo() {
  const { data } = useStatus();
  const version = data?.version ?? APP_VERSION;
  const deployedAt = data?.deployed_at ?? null;
  const details = [`Version ${version}`];
  if (data?.commit && data.commit !== "unknown") details.push(`commit ${data.commit}`);
  if (deployedAt) details.push(`deployed ${utcMinute(deployedAt)}`);
  const label = details.join(", ");
  return (
    <span className="shell__build mono" title={label} data-testid="build-info">
      <span className="sr-only">{label}</span>
      <span aria-hidden="true">v{version}</span>
      {deployedAt ? (
        <>
          <span className="shell__sep" aria-hidden="true">
            ·
          </span>
          <time dateTime={deployedAt} aria-hidden="true">
            {formatDate(deployedAt)}
          </time>
        </>
      ) : null}
    </span>
  );
}
