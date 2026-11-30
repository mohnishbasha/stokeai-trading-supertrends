// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { QueryClient } from "@tanstack/react-query";

/**
 * One QueryClient per app (and per test). Failures surface at once as ErrorState with a
 * Retry button (no silent retries); refetches keep the previous data on screen.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}
