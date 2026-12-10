// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useUiStore } from "../../store/ui";
import { buildRunList } from "../../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse } from "../../test/render";
import { api, ApiError, errorView, unwrap } from "./client";

describe("TS-UI-004 unit_ui_lib_api_client_error_500_surfaces_error_state", () => {
  it("returns the parsed body on success", async () => {
    mockApi({ "GET /api/v1/runs": buildRunList() });
    const data = await unwrap(api.GET("/api/v1/runs", { params: { query: { limit: 5 } } }));
    expect(data.items).toHaveLength(1);
  });

  it("turns a 500 problem into an ApiError with title, detail and request id", async () => {
    mockApi({ "GET /api/v1/runs": () => problemResponse({ detail: "Database unavailable.", request_id: "req-1" }) });
    const err = await unwrap(api.GET("/api/v1/runs", {})).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    const e = err as ApiError;
    expect(e.status).toBe(500);
    expect(e.title).toBe("Internal Server Error");
    expect(e.detail).toBe("Database unavailable.");
    expect(e.requestId).toBe("req-1");
    expect(e.type).toBe("urn:supertrends:problem:internal");
  });

  it("falls back to the x-request-id header when the body is not a problem", async () => {
    mockApi({
      "GET /api/v1/runs": () => new Response("upstream down", { status: 502, headers: { "x-request-id": "req-hdr" } }),
    });
    const e = (await unwrap(api.GET("/api/v1/runs", {})).catch((x: unknown) => x)) as ApiError;
    expect(e.status).toBe(502);
    expect(e.detail).toBeNull();
    expect(e.requestId).toBe("req-hdr");
  });

  it("wraps a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    const e = (await unwrap(api.GET("/api/v1/runs", {})).catch((x: unknown) => x)) as ApiError;
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBeNull();
    expect(e.detail).toBe("Could not reach the Super Trends API.");
  });

  it("maps any error to ErrorState props", () => {
    const e = new ApiError({ status: 500, title: "Internal Server Error", detail: "boom", requestId: "r", type: null });
    expect(errorView(e)).toEqual({ detail: "boom", status: 500, requestId: "r" });
    expect(errorView(new Error("x"))).toEqual({ detail: null, status: null, requestId: null });
  });
});

describe("bearer token on mutating calls", () => {
  it("adds Authorization: Bearer to POST when a token is set, never to GET", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/runs": buildRunList(),
      "POST /api/v1/runs": () => jsonResponse({ run_id: "run-9", state: "queued", trade_date: "2026-11-13" }, 202),
    });
    useUiStore.getState().setToken("tok-abc");
    await unwrap(api.GET("/api/v1/runs", {}));
    await unwrap(api.POST("/api/v1/runs", { body: {} }));
    const [get, post] = calls(fetchMock);
    expect(get?.[2].headers.get("authorization")).toBeNull();
    expect(post?.[2].headers.get("authorization")).toBe("Bearer tok-abc");
  });

  it("sends no Authorization header without a token", async () => {
    const fetchMock = mockApi({
      "POST /api/v1/runs": () => jsonResponse({ run_id: "run-9", state: "queued", trade_date: "2026-11-13" }, 202),
    });
    await unwrap(api.POST("/api/v1/runs", { body: {} }));
    expect(calls(fetchMock)[0]?.[2].headers.get("authorization")).toBeNull();
  });
});
