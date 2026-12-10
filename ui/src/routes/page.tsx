// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, type ReactNode } from "react";
import { documentTitle } from "../lib/appInfo";

/** Sets document.title as "Title, date | Super Trends". */
function useDocumentTitle(title: string, date?: string | null): void {
  useEffect(() => {
    document.title = documentTitle(title, date);
  }, [title, date]);
}

type Props = { title: string; heading?: string; date?: string | null; children: ReactNode };

/** A screen: its h1 (focus target after navigation) and the document title. */
export function Page({ title, heading = title, date, children }: Props) {
  useDocumentTitle(title, date);
  return (
    <div className="page">
      <h1 tabIndex={-1} className="page__title">
        {heading}
      </h1>
      {children}
    </div>
  );
}
