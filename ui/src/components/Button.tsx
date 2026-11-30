// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, type MouseEvent, type ReactNode } from "react";

export type ButtonVariant = "primary" | "secondary" | "quiet" | "destructive";

type Props = {
  label: string;
  variant?: ButtonVariant;
  onClick?: (event: MouseEvent<HTMLButtonElement>) => void;
  disabled?: boolean;
  /** Shown as visible text and linked by aria-describedby (DESIGN C-01, X state). */
  disabledReason?: string;
  loading?: boolean;
  loadingLabel?: string;
  iconLeft?: ReactNode;
  describedBy?: string;
  type?: "button" | "submit";
};

/**
 * Disabled and loading buttons use aria-disabled rather than the native attribute so they stay
 * focusable and their reason can be read (DESIGN 11.2).
 */
export function Button({
  label,
  variant = "secondary",
  onClick,
  disabled = false,
  disabledReason,
  loading = false,
  loadingLabel = "Working",
  iconLeft,
  describedBy,
  type = "button",
}: Props) {
  const hintId = useId();
  const inert = disabled || loading;
  const showHint = disabled && disabledReason !== undefined && disabledReason !== "";
  const described = [describedBy, showHint ? hintId : undefined].filter(Boolean).join(" ");
  return (
    <span className="btn-wrap">
      <button
        type={type}
        className={`btn btn--${variant}`}
        aria-disabled={inert ? "true" : undefined}
        aria-busy={loading ? "true" : undefined}
        aria-label={loading ? loadingLabel : undefined}
        aria-describedby={described === "" ? undefined : described}
        onClick={(event) => {
          if (inert) {
            event.preventDefault();
            return;
          }
          onClick?.(event);
        }}
      >
        {iconLeft !== undefined ? (
          <span className="btn__icon" aria-hidden="true">
            {iconLeft}
          </span>
        ) : null}
        <span className="btn__label" aria-hidden={loading ? "true" : undefined}>
          {label}
        </span>
        {loading ? (
          <span className="btn__working" aria-hidden="true">
            {loadingLabel}
          </span>
        ) : null}
      </button>
      {showHint ? (
        <span id={hintId} className="btn__hint">
          {disabledReason}
        </span>
      ) : null}
    </span>
  );
}
