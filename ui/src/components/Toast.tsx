// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, useRef, useState } from "react";
import { TOAST_MS, useToastStore, type ToastItem } from "../store/toast";

function ToastView({ item }: { item: ToastItem }) {
  const dismiss = useToastStore((s) => s.dismiss);
  const [paused, setPaused] = useState(false);
  const remaining = useRef(TOAST_MS);
  useEffect(() => {
    // Errors are never auto-dismissed; hover and focus pause the timer.
    if (item.kind === "error" || paused) return undefined;
    const started = Date.now();
    const timer = setTimeout(() => dismiss(item.id), remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - started));
    };
  }, [item.id, item.kind, paused, dismiss]);
  return (
    <div
      className={`toast toast--${item.kind}`}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
    >
      <span className="toast__text">{item.message}</span>
      <button type="button" className="btn btn--quiet toast__close" aria-label="Dismiss message" onClick={() => dismiss(item.id)}>
        Dismiss
      </button>
    </div>
  );
}

/**
 * DESIGN C-47. One polite status region that is always mounted so screen readers announce
 * additions. It sits in the page flow below the main content, so it never covers the disclaimer.
 */
export function Toasts() {
  const toasts = useToastStore((s) => s.toasts);
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => (
        <ToastView key={t.id} item={t} />
      ))}
    </div>
  );
}
