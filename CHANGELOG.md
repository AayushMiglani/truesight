# Changelog

All notable changes are listed here. Versions follow [semantic versioning](https://semver.org);
the answer's JSON fields and the exit codes change only in a new major version.

## 0.2.0 - unreleased

### Added

- Published as `truesight-agent` on PyPI with a `truesight` command, and as a Docker image at
  `ghcr.io/minimap-labs/truesight`.
- Any model provider: `TRUESIGHT_LLM_MODEL` takes `provider:model` (Anthropic, OpenAI, Google,
  DeepSeek, Bedrock, Groq, Mistral, Cohere, OpenRouter and others). `TRUESIGHT_LLM_BASE_URL`
  points at any OpenAI-compatible endpoint.
- Connector presets (`sentry`, `github`, `cloudwatch`, `kube`, `grafana`, `datadog`, `db`) built
  into the package, with their read-only server configs. Any preset field can be overridden.
- `truesight init` writes a config; `truesight check` tests the model settings and every
  connector.
- Config discovery: `--config`, `$TRUESIGHT_CONFIG`, `./truesight.toml`,
  `~/.config/truesight/truesight.toml`. `.env` in the current directory is loaded.
- `${VAR:-default}` in connector `env` and `headers`.
- `truesight mcp` serves an `investigate` tool over MCP.
- A public Python API: `from truesight import investigate, Answer, load_config, …`.

### Changed

- `TRUESIGHT_LLM_MODEL` is required and no longer defaults to DeepSeek. Use `provider:model`,
  or keep a bare model name together with `TRUESIGHT_LLM_BASE_URL`.
- `TRUESIGHT_LLM_API_KEY` is optional; each provider's own key variable is used by default.
- `--connectors` is now `--config` (the old flag still works). Without `--config` or
  `--mcp-url`, truesight looks for a config file instead of running with only the echo tool.
- `connectors.example.toml`, `kube-mcp.example.toml` and `dbhub.example.toml` are replaced by the
  built-in presets.

## 0.1.0

- First version: the investigation agent, MCP connectors from a TOML file, Sentry issue
  triggers, Sentry telemetry and the Cloud-OpsBench eval harness.
