# Super Trends for Goose

[Goose](https://github.com/block/goose) talks to Super Trends through its MCP server. Two
entries are in [`toolkit.yaml`](toolkit.yaml); copy the one you want under `extensions:` in
`~/.config/goose/config.yaml`, or add it with `goose configure`.

- **`supertrends` (stdio, local mode).** Goose starts `supertrends mcp`, which serves the API in
  process. The `supertrends` command must be on Goose's `PATH`, with the same database and scoring
  config settings as the CLI. To use a running service instead, set `args` to
  `[--api-url, http://127.0.0.1:8080, mcp]` and add `SUPERTRENDS_API_TOKEN` to `envs` for writes.
- **`supertrends-http` (Streamable HTTP).** Goose posts to `/mcp` on a running service with the
  API bearer token. If your Goose version does not expand environment variables in `headers`,
  paste the token value instead and keep `config.yaml` private.

```yaml
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Super Trends for Goose (https://github.com/block/goose). Copy one entry under `extensions:` in
# ~/.config/goose/config.yaml, or add it with `goose configure`. Field names checked against the
# Goose extension docs and source on 2026-12-01 (ADR-109).
#
# supertrends       stdio, local mode: Goose starts `supertrends mcp`, which serves the API in
#                   process (needs SUPERTRENDS_DATABASE_URL and the scoring config like the CLI).
# supertrends-http  Streamable HTTP to a running service at /mcp with the API bearer token.
#                   Replace the placeholder with the token if your Goose version does not expand
#                   environment variables in headers, and keep config.yaml private.
#
# Every tool result is informational market analysis only; Super Trends places no trades and
# gives no personalized advice.
extensions:
  supertrends:
    name: supertrends
    description: Super Trends daily picks, analysis, rankings, and track record (informational only)
    type: stdio
    cmd: supertrends
    args:
      - mcp
    envs:
      SUPERTRENDS_LOG_LEVEL: warning
    enabled: true
    timeout: 300
  supertrends-http:
    name: supertrends-http
    description: Super Trends over Streamable HTTP (informational only)
    type: streamable_http
    uri: http://127.0.0.1:8080/mcp
    headers:
      Authorization: Bearer ${SUPERTRENDS_API_TOKEN}
    enabled: false
    timeout: 300
```

## Through LiteLLM

On a cluster where `make stokeai-register-litellm` has registered the server (docs/DEPLOYMENT.md
section 6, ADR-137), connect through the LiteLLM MCP gateway instead of the service. Use a LiteLLM
virtual key, not the Super Trends token. The server alias (`supertrends_stage` on staging) is in the
path and prefixes every tool name, for example `supertrends_stage-supertrends_recommend`. This
entry is not part of the validated example file above because it uses LiteLLM's key header.

```yaml
extensions:
  supertrends-litellm:
    name: supertrends-litellm
    description: Super Trends through the LiteLLM MCP gateway (informational only)
    type: streamable_http
    uri: https://llm.openstoke.com/supertrends_stage/mcp
    headers:
      x-litellm-api-key: Bearer ${LITELLM_API_KEY}
    enabled: false
    timeout: 300
```

The server exposes seven tools: `supertrends_recommend`, `supertrends_analyze`,
`supertrends_rank`, `supertrends_watchlist`, `supertrends_status`, `supertrends_track_record`, and
`supertrends_run`. `make harness-validate` starts each stdio entry with its own command line and
checks the tool list.

Field names were checked against the Goose extension docs and source on 2026-12-01 (ADR-109). The LiteLLM path and header follow https://docs.litellm.ai/docs/mcp, checked on 2026-12-10 (ADR-137).

Informational market analysis only. Super Trends places no trades and gives no personalized advice.

The MCP tools are read only, so an agent never trades. The owner's opt-in paper trading on an Alpaca paper account (off by default, ADR-136) runs on the server only, never through these tools.
