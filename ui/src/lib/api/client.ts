// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "../../api/schema";
import { useUiStore } from "../../store/ui";

/**
 * The only way the UI talks to the API: openapi-fetch typed by the generated schema
 * (ui/src/api/schema.d.ts, from docs/openapi.json). No hand-written fetch calls.
 */
export const NETWORK_ERROR_DETAIL = "Could not reach the Super Trends API.";

type ApiErrorFields = {
  status: number | null;
  title: string | null;
  detail: string | null;
  requestId: string | null;
  type: string | null;
};

/** An RFC 9457 problem (or a transport failure) in a shape ErrorState can render. */
export class ApiError extends Error implements ApiErrorFields {
  readonly status: number | null;
  readonly title: string | null;
  readonly detail: string | null;
  readonly requestId: string | null;
  readonly type: string | null;

  constructor(fields: ApiErrorFields) {
    super(fields.detail ?? fields.title ?? (fields.status === null ? "network error" : `HTTP ${fields.status}`));
    this.name = "ApiError";
    this.status = fields.status;
    this.title = fields.title;
    this.detail = fields.detail;
    this.requestId = fields.requestId;
    this.type = fields.type;
  }
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function fromResponse(response: Response, body: unknown): ApiError {
  const problem = typeof body === "object" && body !== null ? (body as Record<string, unknown>) : {};
  return new ApiError({
    status: response.status,
    title: text(problem["title"]),
    detail: text(problem["detail"]),
    requestId: text(problem["request_id"]) ?? response.headers.get("x-request-id"),
    type: text(problem["type"]),
  });
}

/** Adds `Authorization: Bearer <token>` to mutating requests when a token is set. */
export const bearerMiddleware: Middleware = {
  onRequest({ request }) {
    const token = useUiStore.getState().token;
    if (request.method !== "GET" && request.method !== "HEAD" && token !== null) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
};

function origin(): string {
  return typeof window === "undefined" ? "" : window.location.origin;
}

export function createApiClient(baseUrl: string = origin()) {
  // fetch is looked up per call so tests can stub it.
  const client = createClient<paths>({ baseUrl, fetch: (request) => globalThis.fetch(request) });
  client.use(bearerMiddleware);
  return client;
}

export const api = createApiClient();

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Resolve an openapi-fetch call to its data, or throw ApiError. */
export async function unwrap<T>(pending: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await pending;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw new ApiError({ status: null, title: null, detail: NETWORK_ERROR_DETAIL, requestId: null, type: null });
  }
  if (!result.response.ok) throw fromResponse(result.response, result.error);
  return result.data as T;
}

/** ErrorState props for any thrown value. */
export function errorView(err: unknown): { detail: string | null; status: number | null; requestId: string | null } {
  if (err instanceof ApiError) return { detail: err.detail, status: err.status, requestId: err.requestId };
  return { detail: null, status: null, requestId: null };
}

export function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.status === 404;
}
