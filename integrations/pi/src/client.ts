// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** An RFC 9457 problem (or a plain HTTP failure) returned by the Super Trends API. */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: Record<string, unknown> | undefined;

  constructor(status: number, message: string, problem?: Record<string, unknown>) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
  }
}

export interface ClientOptions {
  baseUrl: string;
  token?: string;
  fetch?: typeof fetch;
}

export type Query = Record<string, string | number | undefined>;

export const TOKEN_HINT = "set SUPERTRENDS_API_TOKEN to use write operations";

/** Minimal JSON client. The bearer token is sent on writes only, and never appears in errors. */
export class ApiClient {
  readonly baseUrl: string;
  private readonly token: string | undefined;
  private readonly fetchImpl: typeof fetch;

  constructor(options: ClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.token = options.token;
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
  }

  get hasToken(): boolean {
    return this.token !== undefined;
  }

  get<T = unknown>(path: string, query: Query = {}, signal?: AbortSignal): Promise<T> {
    return this.request<T>("GET", path, { query, signal });
  }

  post<T = unknown>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
    return this.request<T>("POST", path, { body, write: true, signal });
  }

  delete(path: string, signal?: AbortSignal): Promise<void> {
    return this.request<undefined>("DELETE", path, { write: true, signal }).then(() => undefined);
  }

  private async request<T>(
    method: string,
    path: string,
    opts: { query?: Query | undefined; body?: unknown; write?: boolean; signal?: AbortSignal | undefined },
  ): Promise<T> {
    const url = new URL(this.baseUrl + path);
    for (const [key, value] of Object.entries(opts.query ?? {})) {
      if (value !== undefined) url.searchParams.set(key, String(value));
    }
    const headers: Record<string, string> = { accept: "application/json" };
    if (opts.write) {
      if (!this.token) throw new Error(`This operation needs an API token: ${TOKEN_HINT}.`);
      headers["authorization"] = `Bearer ${this.token}`;
    }
    const init: RequestInit = { method, headers };
    if (opts.body !== undefined) {
      headers["content-type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    if (opts.signal) init.signal = opts.signal;

    let response: Response;
    try {
      response = await this.fetchImpl(url, init);
    } catch (error) {
      if (opts.signal?.aborted) throw error;
      const reason = error instanceof Error ? error.message : String(error);
      throw new Error(`Could not reach the Super Trends API at ${this.baseUrl}: ${reason}`, { cause: error });
    }
    const text = await response.text();
    if (!response.ok) throw toApiError(response.status, text);
    return (text ? (JSON.parse(text) as T) : undefined) as T;
  }
}

function toApiError(status: number, text: string): ApiError {
  let problem: Record<string, unknown> | undefined;
  try {
    const parsed: unknown = JSON.parse(text);
    if (parsed && typeof parsed === "object") problem = parsed as Record<string, unknown>;
  } catch {
    problem = undefined;
  }
  const title = typeof problem?.["title"] === "string" ? problem["title"] : undefined;
  const detail = typeof problem?.["detail"] === "string" ? problem["detail"] : undefined;
  if (title && detail) return new ApiError(status, `${title}: ${detail}`, problem);
  if (title ?? detail) return new ApiError(status, (title ?? detail) as string, problem);
  return new ApiError(status, `Super Trends API returned HTTP ${status}`, problem);
}
