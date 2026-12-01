// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { makeTools } from "./helpers.js";

/** The MCP tool list the server exports (`supertrends config export-schema --mcp`). */
const MCP_TOOLS = fileURLToPath(new URL("../../../docs/schemas/mcp-tools.json", import.meta.url));
const CONSTRAINTS = ["type", "pattern", "enum", "minimum", "maximum", "maxItems"] as const;

type JsonSchema = Record<string, unknown> & {
  properties?: Record<string, Record<string, unknown>>;
  required?: string[];
};

interface McpTool {
  name: string;
  description: string;
  inputSchema: JsonSchema;
}

function pick(schema: Record<string, unknown> | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const key of CONSTRAINTS) {
    if (schema?.[key] !== undefined) out[key] = schema[key];
  }
  const items = schema?.["items"] as Record<string, unknown> | undefined;
  if (items) out["items"] = pick(items);
  return out;
}

describe("TS-MCP-014 Pi parameters match the MCP server's input schemas", () => {
  const exported = JSON.parse(readFileSync(MCP_TOOLS, "utf8")) as { tools: McpTool[] };
  const mcp = new Map(exported.tools.map((t) => [t.name, t]));
  const { tools } = makeTools(() => ({}));

  it("has the same seven tool names", () => {
    expect([...tools.keys()].sort()).toEqual([...mcp.keys()].sort());
  });

  it("has the same properties, constraints, and required fields for every tool", () => {
    for (const [name, tool] of tools) {
      const want = mcp.get(name)?.inputSchema;
      const got = tool.parameters as unknown as JsonSchema;
      expect(want, name).toBeDefined();
      expect(Object.keys(got.properties ?? {}).sort(), name).toEqual(
        Object.keys(want?.properties ?? {}).sort(),
      );
      for (const [prop, schema] of Object.entries(want?.properties ?? {})) {
        expect(pick(got.properties?.[prop]), `${name}.${prop}`).toEqual(pick(schema));
      }
      expect([...(got.required ?? [])].sort(), name).toEqual([...(want?.required ?? [])].sort());
      expect(got["additionalProperties"], name).toBe(false);
    }
  });

  it("ends every description with the same notice as the MCP tool", () => {
    const notice = "Informational market analysis only. Super Trends places no trades and gives no personalized advice.";
    for (const [name, tool] of tools) {
      expect(mcp.get(name)?.description.endsWith(notice), name).toBe(true);
      expect(tool.description.endsWith(notice), name).toBe(true);
    }
  });
});
