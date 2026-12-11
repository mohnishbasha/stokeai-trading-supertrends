# Super Trends for Claude Code

Add Super Trends to [Claude Code](https://code.claude.com) as a project MCP server. Save the
snippet below as `.mcp.json` at the project root. The same file is [`mcp.json`](mcp.json).

- **`supertrends` (stdio, local mode).** Claude Code starts `supertrends mcp`, which serves the
  API in process. The `supertrends` command must be on `PATH`, with the same database and scoring
  config settings as the CLI. To use a running service, set `args` to
  `["--api-url", "http://127.0.0.1:8080", "mcp"]` and add `SUPERTRENDS_API_TOKEN` to `env` for
  writes.
- **`supertrends-http` (HTTP).** Claude Code posts to `/mcp` on the service at `SUPERTRENDS_URL`
  (default `http://127.0.0.1:8080`) with `SUPERTRENDS_API_TOKEN` from the environment.

```json
{
  "mcpServers": {
    "supertrends": {
      "command": "supertrends",
      "args": ["mcp"],
      "env": {
        "SUPERTRENDS_LOG_LEVEL": "warning"
      }
    },
    "supertrends-http": {
      "type": "http",
      "url": "${SUPERTRENDS_URL:-http://127.0.0.1:8080}/mcp",
      "headers": {
        "Authorization": "Bearer ${SUPERTRENDS_API_TOKEN}"
      }
    }
  }
}
```

Or add it from the command line:

```bash
claude mcp add --scope project supertrends -- supertrends mcp
claude mcp add --scope project --transport http supertrends-http http://127.0.0.1:8080/mcp \
  --header "Authorization: Bearer ${SUPERTRENDS_API_TOKEN}"
```

## Through LiteLLM

On a cluster where `make stokeai-register-litellm` has registered the server (docs/DEPLOYMENT.md
section 6, ADR-137), connect through the LiteLLM MCP gateway instead of the service. Use a LiteLLM
virtual key, not the Super Trends token. The server alias (`supertrends_stage` on staging) is in the
path and prefixes every tool name, for example `supertrends_stage-supertrends_recommend`. This
entry is not part of the validated example file above because it uses LiteLLM's key header.

```bash
claude mcp add --scope project --transport http supertrends-litellm https://llm.openstoke.com/supertrends_stage/mcp \
  --header "x-litellm-api-key: Bearer ${LITELLM_API_KEY}"
```

Run `claude mcp list` to check the connection. `make harness-validate` starts the stdio entry with
its own command line and checks that it lists the seven tools.

Config format checked against https://code.claude.com/docs/en/mcp on 2026-12-01 (ADR-109). The LiteLLM path and header follow https://docs.litellm.ai/docs/mcp, checked on 2026-12-10 (ADR-137).

Informational market analysis only. Super Trends places no trades and gives no personalized advice.

The MCP tools are read only, so an agent never trades. The owner's opt-in paper trading on an Alpaca paper account (off by default, ADR-136) runs on the server only, never through these tools.
