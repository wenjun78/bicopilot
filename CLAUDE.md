# bicopilot: working notes for AI assistants and contributors

This repository (`wenjun78/bicopilot`) is the one Render deploys (`https://bicopilot.onrender.com`) and the
portfolio links to. `wenjun78/bi-copilot` is the legacy repository; do not push new work there.

- Business definitions live in `semantic/metrics.yaml` only. Never hard-code a metric expression, a status
  filter or a fiscal rule in a prompt, a node or a test; read it from the semantic layer.
- The deterministic compiler (`semantic.compile_sql`) must keep scoring 100 % on `eval/questions.jsonl`
  (`python eval/run.py --min 1.0`). When adding a resolver feature, add a question with gold SQL.
- Every change: `ruff format . && ruff check . && pytest && python eval/run.py --min 0.9`.
- `eval/holdout.jsonl` is held out: 50 questions the compiler was not built against, frozen with their gold SQL
  before anything was scored. Never change the compiler, a prompt or the semantic layer to make one of them pass,
  and never edit a question or its gold SQL afterwards (`eval/holdout_draw.py --check` holds the drawn ones to
  the seed). CI reports the score and gates nothing on it; it fails only when a question's recorded outcome
  changes (`eval/holdout_pin.json`). When general work moves an outcome, say so in the pull request and rewrite
  the pin with `--write-pin`; a question the compiler was changed for moves to `eval/questions.jsonl` and a new
  one replaces it. Quote its figures with the set named ("held-out"), never as the benchmark's accuracy, and a
  model-path figure only from an `eval/llm_eval.py --questions eval/holdout.jsonl` report; say which run.
- Keep the zero-infra path working: no API key, no Docker, no Postgres must still answer questions.
- Langfuse (`trace` extra, `tracing.py`) and DeepEval (`eval` extra, `evaluation.py`) are optional: import them
  inside the functions that need them, never at module level. Their tests keep the spans in memory and use a
  stand-in judge, so they need no key and no network; the CI job `adapters` runs them with both extras installed.
- No model-path figure (accuracy, judged scores, latency, cost) goes into the README or the case study unless
  it comes from a report `eval/llm_eval.py` or `python -m bicopilot.perf` actually produced; say which run.
- Copyright is credited as "wjun78" (LICENSE). Commits are authored as `wenjun78 <151641864+wenjun78@users.noreply.github.com>`
  (the owner's GitHub account); never with a handle or email that reveals a year of birth.
- `deploy/k8s/` is applied to a kind cluster by the CI job `k8s`, and `deploy/k8s/check.sh` is its contract: two
  ready replicas, one shared Redis cache, no failed request across a rolling restart. Change a manifest and the
  check together, and describe it as a test cluster, never as a production deployment.
- `deploy/langfuse/` is a self-hosted Langfuse that the CI job `langfuse` starts with `up.sh`, and
  `deploy/langfuse/check.py` is its contract: every question asked with tracing on is read back through
  Langfuse's API with an observation for each step the copilot recorded. Change the stack and the check
  together, commit no credential (`up.sh` generates them), and describe it as a test instance, never as a
  production deployment.
- `/healthz` is public. Its `commit` field (`config.deployed_commit`, from Render's `RENDER_GIT_COMMIT`) is the
  only deployment detail in it: never add a setting value, a URL, a branch or a service id, and keep every
  existing key. `tests/test_api.py` pins the key set, so a new key is a decision. A failed start is reported
  there, and in the 503 of the data endpoints, by its error class only (`disclosure.public_error`): the message and
  traceback go to the server log, and exception text from startup never goes into a response. `deploy.yml` waits
  for the live site to report the pushed commit (free, no model call); `live-smoke.yml` checks the model path on
  that revision with two live questions on the deployed key, so it is started by hand; it starts by itself only
  when that workflow or `scripts/check_live_queries.py` changes on `main`. Say a deployment is live only when the
  health check reported its commit.
- What an error may say is decided in `src/bicopilot/disclosure.py`. A response never carries an exception's own
  text: use `public_error` (the class name) or `describe` (the class name and a fixed sentence), as `/chat`'s 500,
  `fallback_error`, the trace and `/attachments` do, and keep the schema and the fallback label as they are. The
  one driver text that is shown is a database's complaint about a statement, and only through `sql_error` (in
  `db.run_query`). Log errors through the `bicopilot` logger, whose filter masks credentials; do not print an
  exception or log it elsewhere. A new error path gets a check inside an existing test, with the made-up values of
  the `fictitious` fixture in `tests/conftest.py`: no real host, key or account id goes into a test. The mask is on
  the `bicopilot` and `uvicorn.error` loggers only: a logger named below `bicopilot`, another library's logger and
  Langfuse traces are not masked (README, Limits), so never describe the logs or the traces as free of credentials.
- `experiments/olist-model-lab/` is a lab, not the application: LoRA and QLoRA on a 0.5B open model on a CPU runner,
  and the merged LoRA checkpoint on vLLM, run by the manual workflow `olist-model-lab.yml`. Its figures go into a
  README only from a `RESULTS.md` that workflow produced (branch `model-lab-report/<n>`, copied to
  `experiments/olist-model-lab/results/`); say which run, and never present them as the application's accuracy, as
  a production result, or as a 7B or GPU result. Its libraries stay in its own `requirements.txt` (never in
  `pyproject.toml` or the Docker image), its unit tests beside it (`pytest experiments/olist-model-lab`, a CI step
  of their own, so `tests/` stays the application's suite), and `LLM_VLLM_GUIDED_JSON` stays off by default.
- The only data is the public Olist Brazilian e-commerce dataset (`data/raw/olist.zip`, CC BY-NC-SA 4.0), loaded by
  `data/build_olist.py`. Never add Lenovo or any other private company data, names or numbers.
- Relative time is pinned to the as-of date in `semantic/metrics.yaml` (`as_of_default: 2018-08-31`); tests use the same.
