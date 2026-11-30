// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQuery } from "@tanstack/react-query";
import { api, isNotFound, unwrap } from "./client";
import type { Schemas } from "./types";

export type DemoResponse = Schemas["DemoResponse"];
export type DemoFunction = Schemas["DemoFunction"];

export const demoQueryKey = ["demo"] as const;

/**
 * `GET /api/v1/demo` (ARCHITECTURE section 10, Demo mode). A 404 means demo mode is off: the
 * banner, the Demo link and the tour stay hidden, and the 404 is never retried.
 * `isDemo` is true only once the API has confirmed demo mode.
 */
export function useDemo() {
  const query = useQuery({
    queryKey: demoQueryKey,
    queryFn: () => unwrap(api.GET("/api/v1/demo")),
    retry: false,
    staleTime: 30_000,
  });
  return { ...query, isDemo: query.data !== undefined, isOff: query.isError && isNotFound(query.error) };
}
