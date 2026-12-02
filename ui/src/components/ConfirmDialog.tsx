// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, useId, useRef, type ReactNode } from "react";
import { Button } from "./Button";

type Props = {
  title: string;
  /** Plain-text body. */
  body: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  /** Destructive actions focus Cancel first. */
  destructive?: boolean;
  pending?: boolean;
  /** Shown inside the dialog; the dialog stays open on error. */
  error?: string | null;
  onConfirm: () => void;
  onCancel: () => void;
};

const FOCUSABLE = 'button:not([aria-hidden="true"]), [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

/**
 * DESIGN C-46. Modal dialog: focus moves in on open (Cancel first when destructive), is trapped,
 * Escape cancels, and focus returns to the element that opened it on close.
 */
export function ConfirmDialog({ title, body, confirmLabel, cancelLabel = "Cancel", destructive = false, pending = false, error = null, onConfirm, onCancel }: Props) {
  const titleId = useId();
  const bodyId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(document.activeElement);

  useEffect(() => {
    const root = ref.current;
    const target = opener.current;
    const buttons = root?.querySelectorAll<HTMLElement>("button");
    const first = destructive ? buttons?.[0] : buttons?.[buttons.length - 1];
    first?.focus();
    return () => {
      if (target instanceof HTMLElement && target.isConnected) target.focus();
    };
  }, [destructive]);

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      onCancel();
      return;
    }
    if (event.key !== "Tab") return;
    const items = Array.from(ref.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    const first = items[0];
    const last = items[items.length - 1];
    if (first === undefined || last === undefined) return;
    const active = document.activeElement;
    if (event.shiftKey && (active === first || !ref.current?.contains(active))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (active === last || !ref.current?.contains(active))) {
      event.preventDefault();
      first.focus();
    }
  };

  return (
    <div className="modal-backdrop">
      <div ref={ref} className="modal" role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={bodyId} onKeyDown={onKeyDown}>
        <h2 id={titleId} className="modal__title">
          {title}
        </h2>
        <p id={bodyId} className="modal__body">
          {body}
        </p>
        {error === null ? null : (
          <p role="alert" className="modal__error">
            {error}
          </p>
        )}
        <div className="modal__actions">
          <Button label={cancelLabel} variant="secondary" onClick={onCancel} />
          <Button label={confirmLabel} variant={destructive ? "destructive" : "primary"} loading={pending} loadingLabel="Working" onClick={onConfirm} />
        </div>
      </div>
    </div>
  );
}
