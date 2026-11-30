// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQuery } from "@tanstack/react-query";
import { api, isNotFound, unwrap } from "./client";
import type { Schemas } from "./types";

export type DemoResponse = Schemas["DemoResponse"];
export type DemoFunction = Schemas["DemoFunction"];

export const demoQueryKey = ["demo"] as const;

/**
 * `GET /api/v1/demo` (ARCHITECTURE section 10, Demo mode). A 204 (null data) means demo mode is
 * off: the banner, the Demo link and the tour stay hidden. A 404 from an older server means the
 * same. Never retried. `isDemo` is true only once the API has confirmed demo mode.
 */
export function useDemo() {
  const query = useQuery({
    queryKey: demoQueryKey,
    queryFn: async (): Promise<DemoResponse | null> => (await unwrap(api.GET("/api/v1/demo"))) ?? null,
    retry: false,
    staleTime: 30_000,
  });
  const isOff = query.data === null || (query.isError && isNotFound(query.error));
  return { ...query, isDemo: query.data != null, isOff };
}
