// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { isIsoDate } from "./dates";

describe("isIsoDate", () => {
  it.each(["2026-11-13", "2024-02-29"])("accepts %s", (value) => expect(isIsoDate(value)).toBe(true));
  it.each(["yesterday", "2026-13-01", "2026-02-30", "2026-1-01", ""])("rejects %s", (value) => expect(isIsoDate(value)).toBe(false));
});
