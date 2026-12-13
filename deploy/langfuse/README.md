# Self-hosted Langfuse, and the check that reads the traces back

BI Copilot can send one [Langfuse](https://langfuse.com) trace per question (`src/bicopilot/tracing.py`). This
folder runs Langfuse itself, so tracing can be tried and tested without an account: Docker Compose starts the
server, the copilot traces into it, and a script reads the traces back through Langfuse's API and compares
them with what the copilot recorded on its own.

| File | What it is |
|---|---|
| `docker-compose.yml` | Langfuse's web app and API, its ingestion worker, and their stores: Postgres (projects, keys), ClickHouse (traces), Redis (ingestion queue), MinIO (raw events). The release is pinned; only the web app is published, on `localhost:3000` |
| `up.sh` | Generates every password and key on first use, starts the stack, waits until the API accepts the project keys. `--down` stops it and deletes its data |
| `check.py` | Asks evaluation questions with tracing on and reads every trace back from Langfuse |

## Run it

```bash
pip install -e ".[trace]"
python data/build_olist.py          # the warehouse, if it is not built yet
bash deploy/langfuse/up.sh          # about two minutes the first time: images, then database migrations
python deploy/langfuse/check.py
bash deploy/langfuse/up.sh --down   # stop and delete the data
```

`up.sh` prints the address, the sign-in for the web UI and the three variables that point the copilot at this
instance (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`). Start the API with them set and
`/healthz` reports `"tracing": "langfuse"`; each question then appears under Tracing in the UI.

No credential is committed. The organisation, the project, its API keys and the first user are created by
Langfuse's headless initialisation when the server first starts, from values `up.sh` wrote to
`deploy/langfuse/.env` (git-ignored).

## What the check proves

`check.py` asks eight evaluation questions, chosen so that every outcome is covered (answer, clarification,
refusal, greeting, question about the copilot itself), on the deterministic model, so it needs no model key and
costs nothing. Ingestion is asynchronous (API, object store, queue, worker, ClickHouse), so it then polls
Langfuse's observations endpoint until each trace is complete, and fails if any of this does not hold:

1. every question has a trace in Langfuse, found by the trace id the copilot stored with the run;
2. every step in the copilot's own trace (`router`, `planner.resolve`, `sql.write`, `analyst.critic`, ...) has
   an observation of that name in the Langfuse trace, and every observation has finished;
3. the trace has one root, is named after the agent, and carries the session id, the environment and the
   `role:` and `llm:` tags the copilot set.

The CI job `langfuse` runs `up.sh` and `check.py` on every push and reports the counts on the run. The same
stack serves the **LLM evaluation** workflow: when the repository has no Langfuse secrets, the job starts this
Langfuse, traces the real-model run into it, and the report's Tracing section sets the model calls and tokens
Langfuse recorded beside the run's own count.

## What it is not

A test instance on one machine: one of each store, no backups, no TLS, no high availability, and the data
goes when the runner does. It shows that the tracing integration works against a real Langfuse server and how
that server is run; it is not a production deployment. To keep traces, create a project on Langfuse Cloud or
on a server of your own and set its keys instead: the copilot, `check.py` and the evaluation read
`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` wherever they point.

A trace carries the question, the prompts (with the result rows the analyst agent sees) and the answer. The
data here is the public Olist dataset; think before pointing tracing at anything private.

`docker-compose.yml` is trimmed from the one in [langfuse/langfuse](https://github.com/langfuse/langfuse) (MIT
licence): the AI gateway and the optional settings are left out.
