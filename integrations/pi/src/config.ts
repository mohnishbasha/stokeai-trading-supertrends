// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Connection settings read from the environment. The token is never logged. */
export interface Config {
  baseUrl: string;
  token?: string;
}

export const DEFAULT_API_URL = "http://127.0.0.1:8080";

export function loadConfig(env: Record<string, string | undefined>): Config {
  const url = env["SUPERTRENDS_API_URL"]?.trim();
  const token = env["SUPERTRENDS_API_TOKEN"]?.trim();
  const baseUrl = (url ? url : DEFAULT_API_URL).replace(/\/+$/, "");
  return token ? { baseUrl, token } : { baseUrl };
}
