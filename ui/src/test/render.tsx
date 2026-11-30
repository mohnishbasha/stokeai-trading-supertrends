// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { QueryClient } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi, type Mock } from "vitest";
import { AppProviders } from "../App";
import { createQueryClient } from "../lib/api/queryClient";
import { AppRoutes } from "../routes";
import { buildProblem, type Problem } from "./fixtures";

export type Handler = (request: Request, url: URL) => Response | Promise<Response>;

/** A JSON response, as the API sends it. */
export function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

/** An RFC 9457 problem response with the `request_id` extension the API adds. */
export function problemResponse(overrides: Partial<Problem> = {}): Response {
  const problem = buildProblem(overrides);
  return new Response(JSON.stringify(problem), {
    status: problem.status,
    headers: { "content-type": "application/problem+json", "x-request-id": problem.request_id },
  });
}

function compile(pattern: string): RegExp {
  const escaped = pattern.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/:[A-Za-z_]+/g, "[^/]+");
  return new RegExp(`^${escaped}$`);
}

/**
 * Stub `fetch` with a route table keyed by "METHOD /path" (":param" matches one segment).
 * A value is either a handler returning a Response or a plain body sent as 200 JSON.
 * Unmatched requests get a 404 problem so a missing mock fails loudly.
 */
export function mockApi(routes: Record<string, Handler | object>): Mock<(input: Request) => Promise<Response>> {
  const table = Object.entries(routes).map(([key, value]) => {
    const [method = "GET", path = "/"] = key.split(" ");
    return { method, re: compile(path), value };
  });
  const fetchMock = vi.fn(async (input: Request) => {
    const request = input instanceof Request ? input : new Request(String(input));
    const url = new URL(request.url);
    const hit = table.find((row) => row.method === request.method && row.re.test(url.pathname));
    if (hit === undefined) {
      return problemResponse({ status: 404, title: "Not Found", detail: `No mock for ${request.method} ${url.pathname}` });
    }
    return typeof hit.value === "function" ? (hit.value as Handler)(request, url) : jsonResponse(hit.value);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** The requests a mocked fetch received, as [method, pathname + search, request]. */
export function calls(fetchMock: Mock<(input: Request) => Promise<Response>>): Array<[string, string, Request]> {
  return fetchMock.mock.calls.map(([request]) => {
    const url = new URL(request.url);
    return [request.method, `${url.pathname}${url.search}`, request];
  });
}

type Options = { route?: string; queryClient?: QueryClient };

/** Render inside the app providers (QueryClient) and a MemoryRouter at `route`. */
export function renderWithProviders(
  ui: ReactElement,
  { route = "/", queryClient = createQueryClient() }: Options = {},
): RenderResult & { queryClient: QueryClient; user: ReturnType<typeof userEvent.setup> } {
  const user = userEvent.setup();
  const result = render(
    <AppProviders queryClient={queryClient}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </AppProviders>,
  );
  return { ...result, queryClient, user };
}

/** Render the whole app (shell plus routes) at `route`. */
export function renderApp(route = "/", options: Omit<Options, "route"> = {}) {
  return renderWithProviders(<AppRoutes />, { ...options, route });
}
