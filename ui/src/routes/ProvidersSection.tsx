// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Card } from "../components/Card";

/**
 * Provider and language model health. The API serves no status source yet (DESIGN 9.6 reads
 * GET /api/v1/status), so this shows the unavailable copy until that endpoint exists.
 */
export function ProvidersSection() {
  return (
    <Card heading="Providers and language model">
      <p>Status unavailable. The status service did not answer.</p>
    </Card>
  );
}
