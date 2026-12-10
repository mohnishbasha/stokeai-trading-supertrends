// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { formatInteger } from "../lib/format";
import { Button } from "./Button";
import { Glyph } from "./Glyph";

export const ERROR_FALLBACK_DETAIL = "The Super Trends API did not return a result.";

type Props = {
  title: string;
  /** RFC 9457 problem detail, rendered as plain text. */
  detail?: string | null | undefined;
  status?: number | null | undefined;
  requestId?: string | null | undefined;
  onRetry: () => void;
  retrying?: boolean;
};

/** DESIGN C-11. A failed request always shows a message and a Retry button, never a blank area. */
export function ErrorState({ title, detail, status, requestId, onRetry, retrying = false }: Props) {
  const text = detail !== null && detail !== undefined && detail.trim() !== "" ? detail : ERROR_FALLBACK_DETAIL;
  return (
    <div className="error-state" role="alert">
      <p className="error-state__title">
        <Glyph shape="warn" />
        <span>{title}</span>
      </p>
      <p className="error-state__detail">{text}</p>
      {typeof status === "number" ? <p className="error-state__meta mono">HTTP {formatInteger(status)}</p> : null}
      {requestId !== null && requestId !== undefined && requestId !== "" ? (
        <p className="error-state__meta mono">Request ID: {requestId}</p>
      ) : null}
      <Button label="Retry" loading={retrying} loadingLabel="Retrying" onClick={onRetry} />
    </div>
  );
}
