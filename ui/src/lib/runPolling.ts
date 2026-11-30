// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api/client";
import { queryKeys } from "./api/hooks";
import { RUN_POLL_MS } from "./runSteps";
import { ACTIVE_RUN_STATES } from "./staleness";

/**
 * Poll one run (GET /api/v1/runs/{id}) while it is in an active state. A failed poll keeps the
 * last known data and the polling going, so the caller can show "lost contact" and retry.
 */
export function useRunPolling(id: string | null) {
  return useQuery({
    queryKey: queryKeys.run(id ?? ""),
    queryFn: () => unwrap(api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: id ?? "" } } })),
    enabled: id !== null && id !== "",
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === undefined || ACTIVE_RUN_STATES.has(state) ? RUN_POLL_MS : false;
    },
    staleTime: 0,
  });
}
