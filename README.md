<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/minimap-labs/truesight/main/assets/logo-dark.svg">
    <img src="https://raw.githubusercontent.com/minimap-labs/truesight/main/assets/logo-light.svg" alt="truesight" width="420">
  </picture>
</h1>

truesight investigates a production incident. Give it an alert or a Sentry issue, and it reads
your errors, logs, metrics, deploys, code and database through read-only tools, names the fault
that started the incident (a commit, a config key, a line of code, a resource), and shows the
evidence for it.

It runs on [Pydantic AI](https://pydantic.dev/docs/ai/), works with any major model provider,
and reaches your systems through [MCP](https://modelcontextprotocol.io) servers.

## Quickstart

```bash
uv tool install truesight-agent        # or: pipx install truesight-agent
truesight init
```

`init` asks which systems hold your incident data and writes `truesight.toml`. Then choose a
model and set the credentials it listed, in your shell or in a `.env` file next to
`truesight.toml`:

```bash
TRUESIGHT_LLM_MODEL=anthropic:claude-sonnet-5-5
ANTHROPIC_API_KEY=...
SENTRY_AUTH_TOKEN=...
GITHUB_TOKEN=...
```

Check that every connection works, then investigate:

```bash
truesight check
truesight "checkout p99 latency above 2s since 14:05"
truesight --sentry-issue PROJ-12A
```

`check` starts each connector and confirms its tools without sending a model request. The
investigation prints the answer as JSON.

## Install

| How | Command |
| --- | --- |
| uv | `uv tool install truesight-agent` |
| pipx | `pipx install truesight-agent` |
| pip | `pip install truesight-agent` |
| Docker | `docker pull ghcr.io/minimap-labs/truesight` |

Python 3.12 or later. The built-in connectors start their servers with `npx` (Node.js) or `uvx`
(uv), so install those as well. The Docker image already has both.

## Choose a model

Set `TRUESIGHT_LLM_MODEL` to `provider:model` and set the provider's usual credentials:

| Provider | `TRUESIGHT_LLM_MODEL` | Credentials |
| --- | --- | --- |
| Anthropic | `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| OpenAI | `openai:gpt-5.2` | `OPENAI_API_KEY` |
| Google | `google:gemini-3-pro` | `GOOGLE_API_KEY` |
| DeepSeek | `deepseek:deepseek-chat` | `DEEPSEEK_API_KEY` |
| AWS Bedrock | `bedrock:<model id>` | AWS credentials; `pip install 'truesight-agent[bedrock]'` |
| Groq, Mistral, Cohere | `groq:…`, `mistral:…`, `cohere:…` | the provider's key; install the extra of the same name |
| OpenRouter | `openrouter:<model>` | `OPENROUTER_API_KEY` |

Any other provider that [Pydantic AI supports](https://pydantic.dev/docs/ai/models/) works the
same way. For an OpenAI-compatible endpoint (vLLM, Ollama, a LiteLLM proxy, an internal gateway),
set `TRUESIGHT_LLM_BASE_URL` and put the endpoint's own model name in `TRUESIGHT_LLM_MODEL`.

| Variable | Meaning |
| --- | --- |
| `TRUESIGHT_LLM_MODEL` | required: `provider:model`, or the endpoint's model name with a base URL |
| `TRUESIGHT_LLM_API_KEY` | optional: use this key instead of the provider's own variable |
| `TRUESIGHT_LLM_BASE_URL` | optional: send requests to this OpenAI-compatible endpoint |
| `TRUESIGHT_LLM_TIMEOUT_SECONDS` | optional, default 180 |
| `TRUESIGHT_LLM_MAX_RETRIES` | optional, default 2 |

Incident data goes to the model provider you choose. Pick one your organisation allows.

## Connect your systems

`truesight.toml` lists the systems truesight may read from. Each `[[connector]]` is an MCP
server; the agent sees its tools as `<name>_<tool>`.

```toml
[[connector]]
preset = "sentry"

[[connector]]
preset = "github"

[[connector]]
preset = "db"
name = "orders"
description = "The orders database (read-only SQL)."
env = { DBHUB_DSN = "${ORDERS_DSN}" }
```

### Presets

| Preset | System | Needs |
| --- | --- | --- |
| `sentry` | errors, stack traces, breadcrumbs, releases | `SENTRY_AUTH_TOKEN` (scopes `org:read project:read event:read`); `SENTRY_HOST` for self-hosted |
| `github` | code, commits, diffs, pull requests, tags | `GITHUB_TOKEN` with read access to contents and pull requests |
| `cloudwatch` | AWS logs, metrics, alarms | AWS credentials (`AWS_PROFILE`, `AWS_REGION` optional) |
| `kube` | pods, logs, events, deployments, config maps | a kubeconfig (`KUBECONFIG` optional); Secrets are denied |
| `grafana` | Prometheus, Loki, annotations, alert rules | the [`mcp-grafana`](https://github.com/grafana/mcp-grafana) binary, `GRAFANA_URL`, `GRAFANA_SERVICE_ACCOUNT_TOKEN` |
| `datadog` | logs, metrics, monitors, events, spans | `DD_API_KEY`, `DD_APPLICATION_KEY` |
| `db` | SQL database through [DBHub](https://github.com/bytebase/dbhub): rows, schema, locks, plans | `DBHUB_DSN` for a user with `SELECT` only |

Keep only the systems that hold your data: if logs and metrics live in CloudWatch, leave out
Datadog. The preset definitions are in
[`src/truesight/presets/presets.toml`](src/truesight/presets/presets.toml).

### Connector fields

A field set next to `preset` overrides the preset's value. Without a preset, set them all:

- `name`: lowercase letters and digits, unique; used as the tool prefix
- `description`: one line telling the model what the system knows; it goes into the prompt
- `command` and `args` (a stdio server, with `env`), or `url` (Streamable HTTP, with `headers`)
- `tools`: the server tools the agent may call; every other tool is hidden

`${VAR}` in `env` and `headers` is read from the environment at startup, so secrets stay out of
the file; `${VAR:-default}` makes it optional, and an entry that ends up empty is left out. A
missing required variable stops the run with exit code 2 and names it. Child processes get a
minimal environment (`PATH`, `HOME`, …) plus their `env`.

truesight looks for its config in this order: `--config PATH`, `$TRUESIGHT_CONFIG`,
`./truesight.toml`, then `~/.config/truesight/truesight.toml` (`truesight init --user` writes
there). It also loads `.env` from the current directory without overriding variables that are
already set.

### Read-only by design

The `tools` allowlist is one of three read-only layers. The presets also start each server in its
read-only mode (`--skills=inspect,docs` for Sentry, the `/readonly` GitHub endpoint, a Kubernetes
config with `read_only = true` that denies Secrets, `--disable-write` for Grafana, `readonly`
SQL capped at 200 rows and 30 seconds for DBHub). The third layer is yours: give each server a
read-only credential (a read-only IAM role, Kubernetes RBAC without Secrets, a Grafana Viewer
service account, a database user with `SELECT` only). The generic AWS API server is not a preset
because its one tool runs any AWS CLI command; if you add it, limit it with an IAM policy.

## Investigate

```bash
truesight "disk full on db-1"
truesight --sentry-issue PROJ-12A               # short ID, numeric ID or URL
truesight --sentry-issue PROJ-12A --sentry-org my-org
truesight --context-file runbook.md "payments 5xx spike"
truesight --trace run.json "queue backlog on orders"
```

- `--sentry-issue` needs the `sentry` connector. truesight fetches the issue, its latest event,
  breadcrumbs and `release`/`environment` tag breakdowns before the model's first request, and
  hands them to the model as tool calls it already made.
- `--context-file` appends a UTF-8 file (service names, a runbook, naming rules) to the system
  prompt; up to 100,000 characters.
- `--trace PATH` writes the full message history (tool calls, results, reasoning) as JSON.
- `--mcp-url URL` (repeatable) uses MCP servers over Streamable HTTP instead of a config file.

The alert is limited to 4,000 characters; quote it so a first word such as `check` is not read as
a command. The agent has 20 model requests, up to 80 tool calls and 2,000,000 tokens. Each tool
result is cut to 30,000 characters with a note asking the model to narrow the query. When the
budget runs out, the model gets one last request to answer.

### Answer

truesight prints one JSON object. Its fields are a stable interface: they change only in a new
major version.

- `status`: `established` (tool output shows how the cause produces the symptom and something
  else was ruled out) or `not_established` (some link is inferred; the fields hold the leading
  candidate)
- `summary`: one sentence, what is wrong and where
- `component`, `fault_type`: the thing at fault and a short label for the kind of fault
- `location`: `kind` (`code`, `config`, `change`, `resource`, `dependency`, `other`) and
  `address` (file and line, config key, commit, or resource name)
- `mechanism`: how the fault produces the symptom
- `evidence`: the tool calls and what their output showed
- `ruled_out`: other explanations checked and why each was dropped

Every `evidence` and `ruled_out` entry must name a tool that ran; an answer that fails this is
sent back to the model to fix.

| Exit code | Meaning |
| --- | --- |
| 0 | `established` |
| 3 | `not_established` |
| 1 | the run failed (a connector or the model provider) |
| 2 | bad input or settings |

## Use it from Python

```python
from pathlib import Path

from truesight import investigate, load_config

answer = investigate(
    "checkout p99 latency above 2s since 14:05",
    model="anthropic:claude-sonnet-5-5",
    connectors=load_config(Path("truesight.toml")),
)
print(answer.status, answer.summary, answer.location.address)
```

`investigate_async` is the same for async code. `model` also takes a Pydantic AI `Model`; leave
it out to read `TRUESIGHT_LLM_*`. `build_trigger(sentry_issue="PROJ-12A")` gives the trigger for
a Sentry issue. `Answer.model_json_schema()` returns the answer's JSON Schema.

## Use it from an MCP client

`truesight mcp` serves an `investigate` tool over stdio, so Claude Code, Cursor or any other MCP
client can start an investigation. It reads the same config and environment as the CLI.

```bash
claude mcp add truesight -e TRUESIGHT_LLM_MODEL=anthropic:claude-sonnet-5-5 \
  -- truesight mcp --config /path/to/truesight.toml
```

```json
{
  "mcpServers": {
    "truesight": {
      "command": "truesight",
      "args": ["mcp", "--config", "/path/to/truesight.toml"]
    }
  }
}
```

The tool takes `alert` or `sentry_issue` (with optional `sentry_org` and `extra_context`) and
returns the answer above as structured output. An investigation takes minutes, so raise the
client's tool timeout if it has one.

## Docker

```bash
docker run --rm -v "$PWD:/work" ghcr.io/minimap-labs/truesight check
docker run --rm -v "$PWD:/work" ghcr.io/minimap-labs/truesight "disk full on db-1"
```

The working directory is `/work`, so a mounted `truesight.toml` and `.env` are found. Mount
cloud and cluster credentials under `/home/truesight` (for example
`-v ~/.aws:/home/truesight/.aws:ro`).

## Telemetry

Set `TRUESIGHT_SENTRY_DSN` to send traces to Sentry: the agent run, each model request with token
usage, and each tool call. Optional: `TRUESIGHT_SENTRY_ENVIRONMENT` (default `development`),
`TRUESIGHT_SENTRY_TRACES_SAMPLE_RATE` (default 1.0). Prompts, tool output and stack-frame
variables are left out unless `TRUESIGHT_SENTRY_INCLUDE_CONTENT=true`, because incident data can
hold customer data.

## Development

```bash
uv sync
uv run ruff check && uv run ruff format --check && uv run pyright && uv run pytest -q
uv run truesight --help
```

[`evals/`](evals/README.md) runs truesight on benchmark cases and scores the answers.

Versions follow [semantic versioning](https://semver.org); changes are listed in
[CHANGELOG.md](CHANGELOG.md). To release, set the version in `pyproject.toml`, add it to the
changelog, and push a tag `vX.Y.Z`: the release workflow tests, publishes to PyPI and pushes the
Docker image.

## License

MIT
