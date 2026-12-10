// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { Page } from "./page";

export function NotFound() {
  return (
    <Page title="Page not found">
      <div className="error-state" role="alert">
        <p className="error-state__detail">That address does not match a Super Trends screen.</p>
        <Link to="/">Go to Today</Link>
      </div>
    </Page>
  );
}
