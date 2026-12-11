# Super Trends for OpenCode

Add Super Trends to [OpenCode](https://opencode.ai) as an MCP server. Merge the `mcp` block
below into `opencode.json` (in the project, or `~/.config/opencode/opencode.json`). The same
file is [`opencode.json`](opencode.json).

- **`supertrends` (local).** OpenCode starts `supertrends mcp`, which serves the API in process.
  The `supertrends` command must be on `PATH`, with the same database and scoring config settings
  as the CLI. To use a running service, set `command` to
  `["supertrends", "--api-url", "http://127.0.0.1:8080", "mcp"]` and add `SUPERTRENDS_API_TOKEN`
  to `environment` for writes.
- **`supertrends-http` (remote).** OpenCode posts to `/mcp` on a running service. The token
  comes from `{env:SUPERTRENDS_API_TOKEN}`. Set `"disabled": false` to turn it on.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "supertrends": {
        "type": "local",
        "command": ["supertrends", "mcp"],
        "environment": {
          "SUPERTRENDS_LOG_LEVEL": "warning"
        }
      },
      "supertrends-http": {
        "type": "remote",
        "url": "http://127.0.0.1:8080/mcp",
        "oauth": false,
        "headers": {
          "Authorization": "Bearer {env:SUPERTRENDS_API_TOKEN}"
        },
        "disabled": true
      }
    }
  }
}
```

## Through LiteLLM

On a cluster where `make stokeai-register-litellm` has registered the server (docs/DEPLOYMENT.md
section 6, ADR-137), connect through the LiteLLM MCP gateway instead of the service. Use a LiteLLM
virtual key, not the Super Trends token. The server alias (`supertrends_stage` on staging) is in the
path and prefixes every tool name, for example `supertrends_stage-supertrends_recommend`. This
entry is not part of the validated example file above because it uses LiteLLM's key header.

```json
{
  "mcp": {
    "servers": {
      "supertrends-litellm": {
        "type": "remote",
        "url": "https://llm.openstoke.com/supertrends_stage/mcp",
        "oauth": false,
        "headers": {
          "x-litellm-api-key": "Bearer {env:LITELLM_API_KEY}"
        },
        "disabled": true
      }
    }
  }
}
```

Run `opencode mcp list` to check the connection. `make harness-validate` starts the local entry
with its own command line and checks that it lists the seven tools.

Config format checked against https://opencode.ai/docs/mcp-servers/ on 2026-12-01 (ADR-109). The LiteLLM path and header follow https://docs.litellm.ai/docs/mcp, checked on 2026-12-10 (ADR-137).

Informational market analysis only. Super Trends places no trades and gives no personalized advice.

The MCP tools are read only, so an agent never trades. The owner's opt-in paper trading on an Alpaca paper account (off by default, ADR-136) runs on the server only, never through these tools.
