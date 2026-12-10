// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { resetUiStore } from "./store/ui";

beforeEach(() => {
  localStorage.clear();
  resetUiStore();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.title = "";
  delete document.documentElement.dataset.theme;
});
