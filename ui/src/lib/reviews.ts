// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { PickReview } from "./api/types";

/** Neutral labels for a model review stance (ADR-138). Never a call to act. */
export const STANCE_LABEL: Record<PickReview["stance"], string> = {
  supports: "Evidence supports the label",
  mixed: "Evidence is mixed",
  questions: "Evidence raises questions",
};
