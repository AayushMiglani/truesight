# Evals

`evals/` runs truesight on benchmark cases and scores the answers. It is part of the repository,
not the published package. Each benchmark is an adapter (`evals/benchmarks/`) that lists cases,
starts a case's environment (its MCP servers) and scores an answer; the runner is shared.
Benchmark data stays outside the repository.

The model comes from the same `TRUESIGHT_LLM_*` settings as the CLI (see the main README).
`--model-api responses` uses the OpenAI Responses API and needs `TRUESIGHT_LLM_BASE_URL` and
`TRUESIGHT_LLM_API_KEY`.

## Cloud-OpsBench

Set `CLOUDOPSBENCH_DIR` to a checkout with its `.venv` set up.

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

## Run directories

Each run directory (under `TRUESIGHT_EVAL_RUNS_DIR`, default `runs/evals`) holds `run.json`
(git SHA, prompt hash, model, settings, cases), `prompt.txt`, `results.jsonl` (one record per
case and repeat) and `logs/` (trace and MCP server log per run). A run that fails because of
the model provider, the environment or the timeout is an infra failure: it is not scored, and
`resume` runs it again. A run that ends without a valid answer is an agent failure and scores
as a miss. `report` shows pass@k (cases passed at least once) and pass^k (cases passed every
time), per-group results, failures and tokens.
