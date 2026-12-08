<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo-light.svg" alt="truesight" width="420">
  </picture>
</h1>

truesight will investigate an incident: read logs, deploys, and metrics,
name the likely root cause, and explain it. This repository holds the agent.
Eval data stays outside the repository; see Evals.

## Setup

Python 3.12 and uv. From the repository root, run `uv sync`.

The agent runs on [Pydantic AI](https://pydantic.dev/docs/ai/). The model is DeepSeek
through its OpenAI-compatible chat API. Copy `.env.example` to `.env` and set:

- `TRUESIGHT_LLM_API_KEY` — required
- `TRUESIGHT_LLM_BASE_URL` — optional, default `https://api.deepseek.com`
- `TRUESIGHT_LLM_MODEL` — optional, default `deepseek-flash`
- `TRUESIGHT_LLM_TIMEOUT_SECONDS`, `TRUESIGHT_LLM_MAX_RETRIES` — optional, default 180 and 2

Settings are checked at startup; a missing or invalid value exits with code 2 and names the variable.

To send traces to Sentry (agent run, each model request with token usage, each tool call), set
`TRUESIGHT_SENTRY_DSN`. Optional: `TRUESIGHT_SENTRY_ENVIRONMENT` (default `development`),
`TRUESIGHT_SENTRY_TRACES_SAMPLE_RATE` (default 1.0). Prompts, tool output and stack-frame
variables are left out unless `TRUESIGHT_SENTRY_INCLUDE_CONTENT=true`, because incident data can
hold customer data.

## Run

```bash
uv run --env-file .env python -m truesight "disk full on db-1"
```

`--env-file` makes uv load the variables from `.env` (alternatively, export them in the shell). With no arguments the command prints usage and exits 0.

To use tools from an MCP server over Streamable HTTP, pass its URL. Repeat `--mcp-url` for
more servers; with more than one, each server's tools are prefixed `mcp1_`, `mcp2_`, … in the
order given. Without `--mcp-url`, truesight keeps its built-in echo tool.

```bash
uv run --env-file .env python -m truesight --mcp-url http://127.0.0.1:8000/mcp "disk full on db-1"
```

### Connectors

For production, describe each system truesight reads from in a connectors file and pass it
with `--connectors` (instead of `--mcp-url`). Copy `connectors.example.toml` to
`connectors.toml` (gitignored) and keep only the systems that hold your data: if logs and
metrics live in CloudWatch, drop Datadog, and drop Grafana unless it fronts Prometheus or Loki.

```bash
uv run --env-file .env python -m truesight --connectors connectors.toml "disk full on db-1"
```

Each `[[connector]]` has:

- `name`: lowercase letters and digits; the agent sees its tools as `<name>_<tool>`
- `description`: one line telling the model what the system knows; it goes into the prompt
- `command` and `args` (a stdio server, with `env`) or `url` (Streamable HTTP, with `headers`)
- `tools`: the server tools the agent may call; every other tool is hidden

`${VAR}` in `env` and `headers` is read from the environment at startup, so secrets stay out of
the file; an unset variable exits with code 2. A server that cannot start exits with code 1 and
names the connector. Allowed tools the server does not offer are logged as a warning (tool names
change between server versions); if a server offers none of them, the run fails.

To investigate a Sentry issue, pass `--sentry-issue` with its short ID (`PROJ-12A`), numeric ID or
URL instead of an alert; add `--sentry-org SLUG` when the token can see more than one organization.
This needs a connector named `sentry` that allows `get_issue_details`. Before the model's first
request, truesight fetches the issue and its latest event, plus breadcrumbs and the `release` and
`environment` tag breakdowns when `get_issue_breadcrumbs` and `get_issue_tag_values` are allowed.
These are passed to the model as tool calls it already made, so it can cite them as evidence and
they cost no model requests. If the issue cannot be fetched, the run exits with code 1.

```bash
uv run --env-file .env python -m truesight --connectors connectors.toml --sentry-issue PROJ-12A
```

The `tools` list is one of three read-only layers. Also start each server in its read-only mode
(`--skills=inspect,docs` for Sentry, the `/readonly` GitHub endpoint, `read_only = true` in the
Kubernetes server's config file (copy `kube-mcp.example.toml` to `kube-mcp.toml`; it also denies
Secrets), `--disable-write` for Grafana, `readonly = true` on `execute_sql` in DBHub's config file
(copy `dbhub.example.toml` to `dbhub.toml`; it also caps results at 200 rows and queries at 30
seconds)) and give it a read-only credential (a Sentry token in
`SENTRY_AUTH_TOKEN` with scopes `org:read project:read event:read`, a GitHub token with read access to contents and pull
requests, a read-only IAM role, Kubernetes RBAC without access to Secrets, a Grafana Viewer
service account, a database user with `SELECT` only, in the `DBHUB_DSN` connection string). Child processes get a minimal environment (`PATH`, `HOME`, …) plus their `env`,
so pass cloud credentials such as `AWS_PROFILE` there. The generic AWS API server is left out:
its one tool runs any AWS CLI command, so if you need it (for example to read SQS dead-letter
queues), limit it with an IAM policy such as `sqs:Get*` and `sqs:List*`.

`--context-file` reads a UTF-8 text file and appends it to the system prompt, with or without `--mcp-url`. Use it for a list of service names or a short runbook.

```bash
uv run --env-file .env python -m truesight --context-file services.txt "disk full on db-1"
```

`--trace PATH` writes the run's full message history (tool calls, results, reasoning) as JSON.

The agent has 20 model requests, up to 4 tool calls per request on average (80 in total) and
2,000,000 tokens. Each tool result is cut to its first 30,000 characters, with a note asking the
model to narrow the query. It finishes by calling its built-in `submit_answer` tool; the
answer is checked against its schema, an `established` answer must rule something out, and
every `evidence` and `ruled_out` entry must name a tool that ran. A failing answer is sent back
to the model to fix. When the budget runs out, the model gets one last request offering only
`submit_answer`; an answer that fails the checks there is returned as `not_established` with
the reason in `summary`. The command prints the answer as indented JSON and exits 0 when
`established`, 3 when `not_established`, 1 when the run fails, 2 on bad input or settings.
The alert is limited to 4,000 characters and `--context-file` to 100,000. Answer fields:

- `status`: `established` or `not_established`
- `summary`: one sentence, what is wrong and where
- `component`, `fault_type`: the thing at fault and a short label for the kind of fault
- `location`: `kind` (code, config, change, resource, dependency, other) and `address`
  (file and line, config key, commit, or resource name)
- `mechanism`: how the fault produces the symptom
- `evidence`: the tool calls and what their output showed
- `ruled_out`: other explanations checked and why each was dropped

## Evals

`evals/` runs truesight on benchmark cases and scores the answers. Each benchmark is an
adapter (`evals/benchmarks/`) that lists cases, starts a case's environment (its MCP servers)
and scores an answer; the runner is shared. Benchmark data stays outside the repository.

Cloud-OpsBench: set `CLOUDOPSBENCH_DIR` to a checkout with its `.venv` set up.

```bash
uv run --env-file .env python -m evals run cloudopsbench --cases-file dev.txt --repeats 3
uv run --env-file .env python -m evals resume runs/evals/<run>
uv run python -m evals report runs/evals/<run>
uv run python -m evals compare runs/evals/<run-a> runs/evals/<run-b>
```

`run` options: `--cases-file` (one case id or path per line) or `--sample N --seed S`
(stratified by group), `--repeats K`, `--jobs`, `--max-steps` (default 15), `--timeout`
(seconds per run, default 900), `--prompt-file`, `--model-api chat|responses`, `--tag`.
A local adapter can be passed as a path to a `.py` file that defines `create_benchmark()`.

Each run directory (under `TRUESIGHT_EVAL_RUNS_DIR`, default `runs/evals`) holds `run.json`
(git SHA, prompt hash, model, settings, cases), `prompt.txt`, `results.jsonl` (one record per
case and repeat) and `logs/` (trace and MCP server log per run). A run that fails because of
the model provider, the environment or the timeout is an infra failure: it is not scored, and
`resume` runs it again. A run that ends without a valid answer is an agent failure and scores
as a miss. `report` shows pass@k (cases passed at least once) and pass^k (cases passed every
time), per-group results, failures and tokens.

## Tests and lint

```bash
uv run ruff check
uv run ruff format --check
uv run pyright
uv run pytest -q
```
