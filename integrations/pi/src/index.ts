// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

import { ApiClient } from "./client.js";
import { runSuperTrendsCommand, SUBCOMMANDS } from "./commands.js";
import { loadConfig } from "./config.js";
import { createTools } from "./tools.js";

export interface ExtensionOptions {
  env?: Record<string, string | undefined>;
  fetch?: typeof fetch;
}

/** Build the extension factory; the default export uses `process.env` and the global fetch. */
export function createExtension(options: ExtensionOptions = {}): (pi: ExtensionAPI) => void {
  return (pi) => {
    const config = loadConfig(options.env ?? process.env);
    const client = new ApiClient({ ...config, ...(options.fetch ? { fetch: options.fetch } : {}) });

    for (const tool of createTools(client)) {
      // The tool shapes match ToolDefinition; the generic parameter type is erased on purpose.
      pi.registerTool(tool as unknown as Parameters<ExtensionAPI["registerTool"]>[0]);
    }

    pi.registerCommand("supertrends", {
      description: "Super Trends: today | analyze <ticker> | rank [top]",
      getArgumentCompletions: (prefix) => {
        const items = SUBCOMMANDS.filter((s) => s.startsWith(prefix)).map((s) => ({ value: s, label: s }));
        return items.length > 0 ? items : null;
      },
      handler: async (args) => {
        const content = await runSuperTrendsCommand(args, client);
        pi.sendMessage({ customType: "supertrends", content, display: true });
      },
    });
  };
}

export default createExtension();
