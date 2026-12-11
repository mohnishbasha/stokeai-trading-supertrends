// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/**
 * DESIGN C-13 logo: a rounded --accent tile with a stepped trend line in --on-accent, the
 * StokeAI Handbook tile shape. Decorative; the wordmark text beside it carries the name.
 */
export function Logo({ size = 26 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="var(--accent)" />
      <path
        d="M7 23 H12 V18 H17 V13 H22 V9"
        fill="none"
        stroke="var(--on-accent)"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="22" cy="9" r="2.25" fill="var(--on-accent)" />
    </svg>
  );
}
