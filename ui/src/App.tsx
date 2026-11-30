// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { createQueryClient } from "./lib/api/queryClient";

export const LICENSE_NOTICE = "Copyright Serverless Ventures LLC. Noncommercial use only.";
export const PROJECT_STATEMENT =
  "Super Trends is software for running your own analysis. It provides no signals service. Each user needs their own market data license.";

type Props = { children: ReactNode; queryClient?: QueryClient };

/** Server state (TanStack Query). UI state is the Zustand store in store/ui.ts. */
export function AppProviders({ children, queryClient }: Props) {
  const [client] = useState(() => queryClient ?? createQueryClient());
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
