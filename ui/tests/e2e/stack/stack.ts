// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
// Helpers for the real-stack suite: plain HTTP against the API the UI talks to.

export const BASE_URL = process.env["SMOKE_BASE_URL"] ?? "http://localhost:8080";
const RUN_TIMEOUT_MS = Number(process.env["E2E_RUN_TIMEOUT_SECONDS"] ?? "240") * 1000;
const TERMINAL = new Set(["published", "failed", "superseded"]);

export function token(): string {
  const value = process.env["SUPERTRENDS_API_TOKEN"] ?? "";
  if (!value) throw new Error("SUPERTRENDS_API_TOKEN is not set; make e2e sets it");
  return value;
}

export function runDate(): string {
  const value = process.env["E2E_RUN_DATE"] ?? "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error("E2E_RUN_DATE is not an ISO date; make e2e sets it to the last completed session");
  }
  return value;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<{ status: number; body: T }> {
  const response = await fetch(`${BASE_URL}${path}`, init);
  const text = await response.text();
  return { status: response.status, body: (text ? JSON.parse(text) : null) as T };
}

export function authHeaders(): Record<string, string> {
  return { Authorization: `Bearer ${token()}`, "Content-Type": "application/json" };
}

interface RunBody {
  state: string;
  run_id?: string;
  active_run_id?: string;
}

export async function waitForRun(runId: string): Promise<RunBody> {
  const deadline = Date.now() + RUN_TIMEOUT_MS;
  let body: RunBody = { state: "unknown" };
  while (Date.now() < deadline) {
    body = (await api<RunBody>(`/api/v1/runs/${runId}`)).body;
    if (TERMINAL.has(body.state)) return body;
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  throw new Error(`run ${runId} did not finish in ${RUN_TIMEOUT_MS / 1000}s (state ${body.state})`);
}

/** Trigger a run for `date` (a 409 is followed to its end) and wait until it is terminal. */
export async function publishRun(date: string): Promise<RunBody> {
  const { status, body } = await api<RunBody>("/api/v1/runs", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ date }),
  });
  const runId = status === 409 ? body.active_run_id : body.run_id;
  if ((status !== 202 && status !== 409) || !runId) {
    throw new Error(`POST /api/v1/runs answered ${status}: ${JSON.stringify(body)}`);
  }
  return waitForRun(runId);
}
