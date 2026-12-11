// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Build-time app facts. The version comes from ui/package.json through Vite `define`. */
export const APP_VERSION: string = __APP_VERSION__;
export const PRODUCT_NAME = "Super Trends";

/** SUPERTRENDS_SOURCE_URL default (ADR-017); override at build time with VITE_SOURCE_URL. */
export const SOURCE_URL: string =
  (import.meta.env["VITE_SOURCE_URL"] as string | undefined) ?? "https://github.com/mohnishbasha/stokeai-trading-supertrends";
export const LICENSE_URL = `${SOURCE_URL}/blob/main/LICENSE`;

/** Document title: "Today, 2026-11-13 | Super Trends". */
export function documentTitle(title: string, date?: string | null): string {
  const lead = date !== null && date !== undefined && date !== "" ? `${title}, ${date}` : title;
  return `${lead} | ${PRODUCT_NAME}`;
}

/** Footer legal links (DESIGN C-13). Override at build time with VITE_TERMS_URL and VITE_PRIVACY_URL. */
export const TERMS_URL: string = (import.meta.env["VITE_TERMS_URL"] as string | undefined) ?? `${SOURCE_URL}/blob/main/TERMS.md`;
export const PRIVACY_URL: string =
  (import.meta.env["VITE_PRIVACY_URL"] as string | undefined) ?? `${SOURCE_URL}/blob/main/PRIVACY.md`;
export const COPYRIGHT_OWNER = "Serverless Ventures LLC";
export const COPYRIGHT_YEAR = "2026";
