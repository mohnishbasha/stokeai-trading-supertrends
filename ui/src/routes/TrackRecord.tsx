// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { Page } from "./page";

export function TrackRecord() {
  return (
    <Page title="Track record">
      <EmptyState title="The track record arrives with the outcome tracker in Sprint 6." />
      <Disclaimer />
    </Page>
  );
}
