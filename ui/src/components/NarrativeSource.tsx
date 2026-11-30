// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { Pick } from "../lib/api/types";
import { Badge } from "./Badge";

export const TEMPLATE_SOURCE_TEXT = "Template text (the language model was unavailable or its draft was rejected)";

/** Where the narrative text came from: the model name, or the template. Provenance only. */
export function NarrativeSource({ narrative }: { narrative: NonNullable<Pick["narrative"]> }) {
  const template = narrative.source === "template";
  return (
    <p className="narrative__source">
      {template ? <Badge kind="info" label="Template" /> : <Badge kind="info" label={narrative.model ?? "unknown model"} />}
      <span>{template ? TEMPLATE_SOURCE_TEXT : `Written by a language model (${narrative.model ?? "unknown model"}) from the computed evidence`}</span>
    </p>
  );
}
