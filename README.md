# bi-copilot

An intelligent-BI agent over a **real e-commerce warehouse**: ask in plain language, get a governed answer
(the number, the SQL that produced it, the rows, a chart, the agent trace) from a team of LangGraph agents.
Plus the things a BI team actually asks for: a guarded SQL console, a data dictionary, exports, pasted
PDFs and screenshots as context, and role-based masking.

```
"top 5 categories by revenue last quarter"
   -> planner  : metric=revenue, dimension=category, time=2018 Q2 ("last quarter" vs the as-of date 2018-08-31), top_n=5
   -> sql agent: describe_table(dim_product) -> validate_sql(...) -> SELECT p.category, SUM(oi.price) ... WHERE oi.status='delivered' AND d.year=2018 AND d.quarter=2 ... LIMIT 5
   -> analyst  : "The query returned 5 groups. Highest Revenue (GMV): watches_gifts (BRL 293,015.62); lowest: housewares (BRL 163,100.47)."  + bar chart spec
   -> critic   : pass
```

![Start screen: what the data is, starter questions](docs/home.png)

![An answer: statement, how it was calculated, chart, downloads](docs/chat.png)

**The data is real.** [Olist's Brazilian E-Commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
(Kaggle, CC BY-NC-SA 4.0): 99,441 orders, 112,650 item lines, 96,096 customers, 3,095 sellers, 32,951 products,
99,224 reviews and a million geolocation points, September 2016 to August 2018, amounts in BRL. `data/build_olist.py`
turns the nine raw files into a star schema and makes the master-data problems in the source visible instead of
hiding them: the raw data issues a new `customer_id` per order, so a **golden customer record** merges 99,441 IDs
into 96,096 people (one person had 17); 547 orders carry duplicate reviews; 610 products have no category.

Everything the agents know about the business comes from a **semantic layer** (`semantic/metrics.yaml`): what
"revenue" means (delivered orders only, freight excluded, BRL), that "customers" are golden records and never
raw IDs, that "state" is the buyer's unless the question is about sellers. The model never guesses a definition.

Runs with **zero infrastructure** (SQLite, in-memory vectors, no API key: a deterministic compiler stands in for
the model) and with **Postgres + pgvector / Milvus + Redis + an LLM** for the real thing. Same code path either way.

## Detailed engineering case study

For background, architecture, a step-by-step request walkthrough, explanations of the terms (RAG, LangGraph,
RRF, ReAct, A2A), engineering decisions, evaluation evidence, limitations and interview questions, see
**[PROJECT_CASE_STUDY.md](PROJECT_CASE_STUDY.md)**. The [held-out evaluation](#held-out-questions) compares
the compiler alone (22/45) with the full assistant (43/45) on queries with reference SQL.

## What is in the box

| Piece | Where | What it does |
|---|---|---|
| Warehouse | `data/build_olist.py`, `data/schema.sql` | Olist raw files (committed zipped) -> `fact_orders`, `fact_order_items`, `fact_payments`, `fact_reviews`, `dim_customer` (golden record), `dim_seller`, `dim_product` (English categories + 10 groups), `dim_date`, `dim_geo` (per zip prefix) |
| Semantic layer | `semantic/metrics.yaml`, `semantic/glossary.md` | 19 governed metrics (GMV, freight ratio, AOV, basket size, customers, repeat rate, review score, low-review rate, on-time / late delivery, delivery days, cancellation rate, installments...), 17 dimensions with aliases and allowed values, 8 business rules, ambiguity map, two base tables with ordered joins |
| Data dictionary | `semantic/dictionary.yaml`, `src/bicopilot/dictionary.py` | Business description of every column + live profile (rows, distinct, null %, min/max, top values) + which metrics use it; served at `/dictionary`, shown in the UI, chunked into retrieval, and used to answer "which column tells me if an order was late?" |
| Field mapping | `src/bicopilot/semantic.py` | Phrase -> metric/dimension id, filter values (state codes need a cue, review scores need the word), calendar and relative time against an as-of date, top-N with "worst" following bad-is-high metrics, YoY/QoQ; ambiguous phrases ("delivery", "performance") become a clarifying question |
| Deterministic compiler | same | Builds SQL from the YAML definitions and selects the appropriate table and joins. Fully resolved plans keep the compiled SQL. For more complex requests the model can write SQL. |
| Hybrid RAG + rerank | `src/bicopilot/retrieval.py`, `rerank.py` | BM25 + embeddings fused with RRF over glossary, metric/dimension cards and dictionary chunks, plus structured hits; reranked (LLM, flashrank cross-encoder or lexical). Vector store: memory, pgvector or Milvus |
| Multi-agent graph | `src/bicopilot/agents/` | Supervisor + planner / SQL / analyst sub-graphs on one shared state. Plan-and-Execute; ReAct with bound tools (`describe_table`, `sample_values`, `validate_sql`) and a repair loop; Reflection critic |
| SQL guard + executor | `src/bicopilot/sqlguard.py`, `db.py` | sqlglot parse, single SELECT, table allowlist, LIMIT, dialect transpile (SQLite, Postgres, MySQL, T-SQL, Snowflake); read-only run with timeout and row cap |
| Role masking | `src/bicopilot/access.py` | Viewer role hides columns flagged in the dictionary (customer IDs, review text) three ways: SQL rewrite on the AST, row post-filter, prompt note. Applies to chat and console |
| SQL console | `POST /sql`, `/sql/explain` | Hand-written SQL through the same guard and executor; the analyst agent explains a result set |
| Exports | `POST /export`, `/export/conversation` | CSV, XLSX (styled, About sheet), JSON, TXT, Markdown for any result; conversation as Markdown/JSON |
| Attachments | `POST /attachments` | PDF text (pypdf), CSV/text, images via the chat model's vision; extracted text rides with the question into the planner and SQL agent |
| Answer cache + limits | `cache.py`, `limits.py` | Redis or in-process cache keyed on question + as-of + role + semantic-layer hash; per-visitor and site-wide daily limits; Bearer-protected logs |
| A2A | `a2a.py`, `agents/reporting_agent.py`, `weekly-report.yml` | Agent Card + JSON-RPC `message/send`; a second agent compiles a weekly briefing and commits it |
| How it was calculated | `semantic.method_detail`, analyst `method` | Every answer carries the analyst's one-line method plus the layer's definition, formula, mandatory filters, resolved period, grouping and filters |
| Fast path | `agents/planner.py`, `agents/sql_agent.py` | A question the layer fully explains skips the model for routing, planning, exploration, SQL and rerank; the model interprets and criticises only: two model calls, where the full agent path took 7 to 11 (8.2 on average over the 27 [held-out questions](#held-out-questions) that went down it in run 7). One live trace took 14.3 s, before the last two calls were removed, against 30-40 s for the full path; not re-measured since |
| UI | `web/` | React + Vite + Recharts, designed for external users: Chat (statement, method, chart, table, SQL, trace, downloads, open-in-console, paste/drop attachments), SQL console (aligned schema browser, history, explain, downloads), Data dictionary (join map, profiles, data-quality notes, search), analyst/viewer switch, light and dark, phone to desktop |
| Eval | `eval/` | The [development set](eval/questions.jsonl) has 60 questions, 50 with reference SQL. The [held-out set](#held-out-questions) has 50 questions, 45 with reference SQL. Status accuracy covers every question. Execution accuracy compares result sets only where reference SQL exists. |
| LLM eval | `eval/llm_eval.py`, `evaluation.py` | The same questions through the real model: execution accuracy plus answer correctness, faithfulness and relevancy judged with DeepEval, with latency, tokens and cost -> `eval/llm_report.md`. Needs a key; two full runs on the development questions and one on the held-out questions are published, [below](#evaluate-trace-and-measure-the-model-path) |
| Grounded answers | `agents/grounded.py` | The figures, group names, extremes and chart of an answer are rendered from the returned rows with the metric's own units; the model's prose is not presented as fact. SQL compiled from a fully resolved plan is final: the critic can send model-written SQL back for repair, not the compiler's |
| Usage, latency, cost | `usage.py`, `perf.py` | Every question records its model calls, tokens and (once a price is set) cost. `python -m bicopilot.perf` and `/admin/api/performance` report p50/p95 latency, tokens and cost per question by answer path |
| Tracing | `tracing.py`, `deploy/langfuse/` | Optional Langfuse: one trace per question, agent steps as spans, model calls as generations. Off unless the keys are set. `deploy/langfuse/` runs Langfuse itself with Docker Compose; CI starts it on every push, asks questions with tracing on and reads each trace back through Langfuse's API, step for step ([details](deploy/langfuse/README.md)) |
| Kubernetes | `deploy/k8s/` | Two API replicas share one Redis cache. CI checks that a reply generated by one replica is a cache hit on the other, then sends [health checks](deploy/k8s/checks/probe-pod.yaml) through the Service during a rolling restart. [Test details](deploy/k8s/README.md) |
| Model lab | `experiments/olist-model-lab/` | A side experiment, not part of the application: LoRA and QLoRA adapters (rank 4, 0.05% of the weights) teach a 0.5B open model to write this warehouse's SQL on a CPU runner, and the merged LoRA checkpoint is served through vLLM. Model-written SQL returned the right rows on 5 and 7 of 12 benchmark questions after training, from 0 and 1 before; [below](#model-lab-lora-qlora-and-vllm) |
| Tests | `tests/` | 103 tests: resolver, compiler, guard, tools, rerankers, Milvus store, cache, limits, fallback, console, masking, exports, attachments, admin analytics, graph, API, A2A, usage, latency report, tracing, evaluation, report redaction, grounded answers (a stand-in model that invents figures and insists on rewriting SQL). CI runs SQLite + Milvus Lite, Postgres + pgvector + Redis, and the DeepEval and Langfuse adapters; separate jobs check the Kubernetes manifests and the self-hosted Langfuse, and the model lab's six unit tests run as a step of their own |

![SQL console with schema browser](docs/console.png)

![Data dictionary: the join map](docs/dictionary.png)

## Run it

```bash
git clone https://github.com/wenjun78/bicopilot.git && cd bicopilot
python -m venv .venv && source .venv/bin/activate     # .venv\Scripts\activate on Windows
pip install -e ".[dev]"
python data/build_olist.py       # unzips data/raw/olist.zip and builds the warehouse CSVs (~15 s)
python -m bicopilot              # API on http://127.0.0.1:8080  (POST /chat works immediately)
```

UI: `cd web && npm install && npm run build`, then restart the API and open http://127.0.0.1:8080.
For hot reload during UI work: `npm run dev` (proxies to the API on 8080).

With a model: `LLM_PROVIDER=openai`, `LLM_API_KEY=...`, `EMBEDDING_PROVIDER=openai`, `RERANKER=llm` in `.env`
(see `.env.example`). Any OpenAI-compatible endpoint works via `LLM_BASE_URL`. Image attachments need the model.

Postgres + pgvector + Redis: `docker compose up --build`, or set `DATABASE_URL`, `VECTOR_BACKEND=pgvector` and
`CACHE_URL=redis://...` against your own instances (Neon works). Milvus instead: `pip install -e ".[milvus]"` and
`VECTOR_BACKEND=milvus` (Milvus Lite file, or `MILVUS_URI`/`MILVUS_TOKEN` for a server or Zilliz Cloud).

```bash
make test        # pytest
make eval        # eval/run.py --min 0.8 -> eval/report.md
make holdout     # the held-out questions -> eval/holdout_report.md (reported; fails only if a recorded outcome changed)
make llm-eval    # eval/llm_eval.py: the model path, judged -> eval/llm_report.md (needs a key)
make perf        # latency percentiles, tokens and cost over the recorded questions
make report      # agents/reporting_agent.py over A2A -> report.md
python eval/export_demo.py   # pre-compute the static demo bundle (web/public/demo/results.json)
```

## Evaluate, trace and measure the model path

`make eval` tests the compiler on 60 development questions. The evaluator checks the response status
for all 60 and compares result sets for the 50 with reference SQL. The [held-out evaluation](#held-out-questions)
uses a separate set of 50 questions, 45 with reference SQL.

The two development runs below used the same questions, reference SQL and scoring. Both ran on GitHub Actions
with SQLite and `gpt-5.6-sol` at reasoning effort `low`. The same model judged the answers.
[Run 4](https://github.com/wenjun78/bicopilot/actions/runs/48918388804) on 12 December 2026 used the original
workflow. [Run 6](https://github.com/wenjun78/bicopilot/actions/runs/49116234642) on 13 December followed the
changes described below. The [run 4 report](https://github.com/wenjun78/bicopilot/blob/llm-eval-report/4/eval/llm_report.md)
and [run 6 report](eval/llm_report.md) give the cost estimates to four decimal places.

| Measure | Run 4 | Run 6 |
|---|---|---|
| Execution accuracy, 50 gold-SQL questions | 88% (44 of 50) | 100% (50 of 50) |
| Status accuracy, 60 questions (answer, clarify, refuse, greet, meta) | 100% | 100% |
| Answer correctness, judged against the gold rows (G-Eval) | 0.82 mean; 66% at 0.70 or above | 0.97 mean; 94% at 0.70 or above |
| Faithfulness to the returned rows | 0.99 mean; 100% at 0.70 or above | 0.98 mean; 98% at 0.70 or above |
| Answer relevancy | 0.94 mean; 96% at 0.70 or above | 0.99 mean; 100% at 0.70 or above |
| Questions that needed a repair loop | 17 | 0 |
| Latency per question | p50 5.8 s, p95 16.9 s | p50 4.5 s, p95 7.4 s |
| Estimated model cost per question | US$0.0312 | US$0.0176 |
| Mean model calls and tokens per question | 2.7 calls, 2,661 tokens in, 595 out | 1.9 calls, 1,714 tokens in, 302 out |

Across the same 60 development questions, p95 latency fell **56%** (16.9 to 7.4 seconds) and estimated
model cost per question fell **43.6%** (`(0.0312 − 0.0176) / 0.0312 × 100`). Both reports price one million
input tokens at US$5 and one million output tokens at US$30, before any cached-input discounts.

What changed between the runs. In run 4 all six execution misses came after a repair loop: the critic asked for
a revision of SQL the compiler had produced, and the model's rewrite returned a time series newest-first (four
questions) or changed the grain of a metric (two). Since
[pull request 8](https://github.com/wenjun78/bicopilot/pull/8), SQL compiled from a fully resolved plan is
final; the critic can still send model-written SQL back for repair. The figures, group names and chart of an
answer are now rendered from the returned rows (`agents/grounded.py`) instead of being taken from the model's
prose, which is what moved answer correctness: in run 4 a prose summary of a 27-row table scored low even when
the table beside it matched the gold rows.

All 50 development questions with reference SQL took the fast path in run 6. The compiler generated the SQL
for each one. The 50/50 result shows that the assistant preserved those queries after the change.
The [held-out run](#held-out-questions) also tested questions where the model wrote SQL.
Timing and estimated cost cover all 60 development questions on the CI runner.

### Held-out questions

The [50 held-out questions](eval/holdout.jsonl) all count towards status accuracy.
The first three groups below have reference SQL and account for all 45 execution comparisons.

- **15 drawn** with a fixed seed from the semantic layer's metrics, dimensions, filters and periods, in the
  development set's mix of shapes and in the layer's own vocabulary. `eval/holdout_draw.py` makes the draw and
  assembles the gold SQL from the layer with no application code; `--check` holds the file to it. Four draws were
  replaced before the freeze because their gold result could not be compared fairly (a tie at a top-N cut, a
  group of missing values); the script names them.
- **15 drawn the same way and reworded** as full sentences.
- **15 written by hand to go beyond what the compiler was designed for**: two filters at once, either-or and
  excluding filters, thresholds on a group, date ranges, two metrics in one answer.
- **5 that should not get a figure**: two to clarify, a refusal, a greeting and a definition.

Questions and gold SQL were committed (`077f190`) before the compiler or a model was run on them, and nothing in
`src/` was changed for them. First scores, with the same comparison of result sets as above:

| Measure | Compiler alone, no model | Model path, [run 7](https://github.com/wenjun78/bicopilot/actions/runs/49911664935) |
|---|---|---|
| Execution accuracy, 45 gold-SQL questions | 49% (22 of 45) | 96% (43 of 45) |
| Drawn, layer vocabulary | 15 of 15 | 15 of 15 |
| Drawn, reworded | 4 of 15 | 13 of 15 |
| Beyond the compiler's design | 3 of 15 | 15 of 15 |
| Status accuracy, 50 questions | 88% | 100% |
| Answer correctness, judged against the gold rows (G-Eval) | | 0.91 mean; 87% at 0.70 or above |
| Faithfulness to the returned rows | | 1.00 mean; 100% at 0.70 or above |
| Answer relevancy | | 0.96 mean; 96% at 0.70 or above |
| Latency per question | about 0.1 s | p50 15.0 s, p95 21.3 s |
| Estimated model cost per question at the same token prices | No model call | US$0.0629 (5.5 calls, 7,875 tokens in, 785 out) |

Run 7 is LLM evaluation run 7 of 16 December 2026 (UTC): `gpt-5.6-sol` at reasoning effort `low`, judged by the
same model, on a GitHub Actions runner at commit `768e810`. Its report is
[`eval/holdout_llm_report.md`](eval/holdout_llm_report.md), the compiler's is
[`eval/holdout_report.md`](eval/holdout_report.md), and the run's per-question data and log are on branch
`llm-eval-report/7`.

What it shows. In its own vocabulary the compiler does as well as on the questions it was built against; reworded,
it answers 4 of 15, and the third group is outside its design. The model path closes most of that gap, at a price:
27 questions went down the full agent path, where the model plans and writes the SQL (8.2 model calls, p50 17.1 s
and $0.096 a question), and all 27 came back right.

Both misses are on the fast path, where the semantic layer believed it had explained the whole question and the
model does not write the SQL. "Compare 2018 revenue with 2017 for each category group" was answered for 2018 alone;
the critic asked for a revision, and compiled SQL has been final since pull request 8. "How did total payments in
Q2 2018 compare with Q1 2018 for repeat and one-time customers?" became two filters that contradict each other, and
the answer said that no rows matched. The compiler alone has more of the same. Of its 23 misses, 20 are answers to
a different question (another metric or grouping, or a filter, a threshold, a date range or a comparison dropped),
two are SQL errors and one is a request to clarify; with no model behind it, it also met the refusal, the greeting
and the definition with a clarifying question. None of this is fixed here: a held-out question the compiler is changed for stops
being held out, so it would move to the development set and be replaced.

Four answers with the right result set were judged below 0.70 for correctness: the text lists five rows of a 27-row
or 12-row result and points to the table, and the judge reads only the text.

The 45 execution comparisons come from a single held-out run. Approximate 95% Wilson intervals are 85% to 99%
for 43 of 45 and 35% to 63% for 22 of 45. The CI runner measured latency and cost across all 50 prompts.

CI runs the compiler on these questions on every pull request and every push to `main`, and gates nothing on the
score. It fails only when a question's recorded outcome changes, in either direction (`eval/holdout_pin.json`), so
a held-out question can be neither quietly fixed nor quietly broken. `make holdout` does the same locally, and
`python eval/llm_eval.py --questions eval/holdout.jsonl` (or the `questions` input of the LLM evaluation workflow)
repeats the model-path run.

**Judged evaluation.** By default, `eval/llm_eval.py` checks response status on all 60 development questions.
For the 50 with reference SQL it compares result sets and uses [DeepEval](https://github.com/confident-ai/deepeval)
to judge answer correctness against the reference rows, faithfulness to the rows the copilot returned,
and answer relevancy.

```bash
pip install -e ".[eval]"
LLM_PROVIDER=openai LLM_API_KEY=... python eval/llm_eval.py --limit 10    # a first, cheap pass
LLM_PROVIDER=openai LLM_API_KEY=... python eval/llm_eval.py               # all 60: several hundred model calls
```

The judge runs on the same endpoint and key, with the agents' request settings; `EVAL_JUDGE_MODEL` picks another
model, which must accept `LLM_REASONING_EFFORT` as the agents' model does. The report says which model, which
judge, which prices and when. The **LLM evaluation** workflow (Actions tab, started by hand) runs the same
thing with the `LLM_API_KEY` repository secret. It puts the report in the run summary and pushes the report and
the run log, with any credential removed (`eval/redact.py`), to a branch named `llm-eval-report/<run number>`;
a pull request that copies the report from that branch is how a run's figures reach `main`.

**Latency, tokens and cost.** Every question records its model calls and tokens: `usage` in the `/chat`
response, columns in `copilot_runs`. Set `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK` (USD per
million tokens) to get the cost too: those rates on every token, with no cached-input discount, so a provider
that discounts cached input bills less. `python -m bicopilot.perf --days 30` prints p50/p95 latency, tokens and cost
per question for each answer path (full agent path, fast path, deterministic compiler), `/admin/api/performance`
serves the same figures, and the evaluation report includes them for its own run. Cache hits are counted and
left out of the latency figures.

**Tracing.** `pip install -e ".[trace]"` and set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to send one
[Langfuse](https://langfuse.com) trace per question: the agent steps as spans, each model call as a generation
with its prompt, output, tokens and latency. It is off by default, and `/healthz` shows `"tracing": "langfuse"`
when it is on. A trace carries the question, the prompts (with the result rows the analyst agent sees) and the
answer, so point it only at data you may send to Langfuse.

No Langfuse account is needed to try it or to test it. `bash deploy/langfuse/up.sh` starts a self-hosted
Langfuse with Docker Compose (web app, worker, Postgres, ClickHouse, Redis, MinIO), with its project and API
keys created at start-up, and `python deploy/langfuse/check.py` asks questions with tracing on and reads every
trace back through Langfuse's API: each step the copilot recorded must have an observation in its trace. The
CI job `langfuse` does both on every push, and the LLM evaluation workflow starts the same stack when the
repository has no Langfuse secrets, so its report can set what Langfuse recorded beside the run's own count of
model calls and tokens. It is a test instance, not a production deployment;
[deploy/langfuse/README.md](deploy/langfuse/README.md) has the details.

Two real-model runs have been traced this way, each into a Langfuse 4.97.0 started inside the job, and in both
Langfuse returned the same model calls and tokens the copilot counted itself:

| | Run 5 (first 10 questions, no judge) | Run 6 (all 60 questions) |
|---|---|---|
| Traces | 10 | 60 |
| Observations | 626 | 2,450 |
| Model calls | 32 | 113 |
| Tokens in / out | 25,636 / 4,743 | 102,855 / 18,107 |
| Cost of those calls, as Langfuse priced them | $0.2794 | $1.0297 |
| The same calls at $5 in and $30 out per million tokens | $0.2705 | $1.0575 |

[Run 5](https://github.com/wenjun78/bicopilot/actions/runs/49110411006) and
[run 6](https://github.com/wenjun78/bicopilot/actions/runs/49116234642) are both from 13 December 2026; their
reports and logs are on the branches `llm-eval-report/5` and `llm-eval-report/6`. The judge's calls are not
traced.

## Model lab: LoRA, QLoRA and vLLM

The [model lab](experiments/olist-model-lab/README.md) tests a small model separately from the application.
In development run 6, the compiler wrote all 50 queries. The lab measures how often the fine-tuned model
can generate SQL that returns the right rows. It uses
`Qwen2.5-Coder-0.5B-Instruct`, rank-4 LoRA adapters (270,336 trainable parameters, 0.0547% of the model), once
on the FP32 model and once on the 4-bit NF4 model (QLoRA), on a CPU runner. Every query the model writes goes
through the SQL guard, runs on the warehouse and is compared with the reference rows.

| Run 5, 14 December 2026 | LoRA | QLoRA |
|---|---|---|
| Right rows on 12 benchmark questions, before training | 0 | 1 |
| Right rows on the same 12, after training | **5** | **7** |
| Peak process memory | 5,530 MiB | 4,361 MiB (21% lower) |

The merged LoRA checkpoint was then served by vLLM through its OpenAI-compatible API: the same 5 of 12 through
the server, four requests running at once, 1,024 of the 1,707 prompt tokens in that batch reused from the
prefix cache (59.99%), and 4 of 4 questions answered by BI Copilot's own graph on the served model.

**How to read it.** This is the method end to end at the smallest scale that runs for free: a 0.5B model on a
CPU, 48 training pairs written by the compiler, 12 questions from the benchmark's own development set, one run
per mode. It says nothing about a 7B model on a GPU, and 5 and 7 of 12 is far below the compiler, which is why
the application's answer path is unchanged. The lab's libraries are installed in its own job, and the one
setting it adds to the application (`LLM_VLLM_GUIDED_JSON`) is off unless set.

The figures are from [`results/RESULTS.md`](experiments/olist-model-lab/results/RESULTS.md), written by
[run 5](https://github.com/wenjun78/bicopilot/actions/runs/49217812109) of the manual workflow **Model lab
(LoRA, QLoRA, vLLM)**; the JSON beside it holds every query the model wrote. An earlier run of the same code
gave the same counts.

## How a question flows

```
                      ┌────────────┐
  question ─────────► │   router   │ greeting / meta (incl. "which column…" from the dictionary) / out-of-scope ──► respond
  (+ pasted PDF/      └─────┬──────┘
    image text)             │ data question
                 ┌──────────▼──────────┐
                 │   PLANNER agent     │  resolve (field mapping, attachment text) → plan (LLM corrects draft) → retrieve (hybrid RAG + rerank)
                 └──────────┬──────────┘
            needs clarification? ──────────────────────────────────────► respond (options)
                            │
                 ┌──────────▼──────────┐
                 │     SQL agent       │  explore (ReAct: describe_table / sample_values / validate_sql, ≤4 calls)
                 │                     │  → write (compiler draft + observations) → guard (+ viewer mask) → execute
                 │                     │       ▲                                        │ error
                 │                     │       └───────────── repair ◄─────────────────┘  (max 2)
                 └──────────┬──────────┘
            unrecoverable? ────────────────────────────────────────────► respond (error + attempts)
                            │
                 ┌──────────▼──────────┐
                 │   ANALYST agent     │  interpret (summary, insights, chart spec, caveats) → critic
                 └──────────┬──────────┘
            critic: revise ──────────────► back to SQL agent with a fix hint (max 1)
                            │ pass
                            ▼
                     respond (+ row post-filter for the viewer role)
```

Every node appends to a trace, so the UI shows which agent did what, the SQL agent's tool calls and observations,
which chunks were retrieved and why (BM25 rank, dense rank, rerank move, structured), every SQL attempt and the
critic's verdict.

![Trace tab](docs/trace.png)

## Design choices worth asking about

- **Governed metrics, not free-form text-to-SQL.** Text-to-SQL on a raw schema fails on *meaning* ("revenue"
  with canceled orders in it, "customers" counted on per-order IDs) long before it fails on syntax. The resolver
  maps language to metric ids; the compiler emits the metric's canonical expression, mandatory filters and base
  table; the LLM is asked to *refine* a correct draft. Hallucinated columns cannot survive the guard.
- **The golden record is the point.** The source's per-order customer IDs are exactly the master-data problem
  a BI team meets first; the loader resolves it once and the semantic layer says "customers means golden records",
  so every agent counts people, not orders.
- **Confident resolution is the fast path.** When the semantic layer names the metric, nothing is ambiguous and no
  word of the question is left unexplained, the plan and the SQL are deterministic and the model is called only
  for the analysis and the critic: two model calls, where the full agent path took 7 to 11 in run 7 (8.2 on average over the 27 held-out questions that went down it). The latest cited live trace was 14.3 s before the router and reranker were removed;
  the post-change latency has not yet been re-measured. A residual word ("excluding", "place"), an ambiguous phrase or a pasted file brings the planner and the
  ReAct SQL agent back in. The trace says which path ran.
- **Every answer says how it was calculated.** The analyst writes a one-line method; the semantic layer adds the
  definition, the formula, the mandatory filters, the resolved period and the grouping, so a business reader can
  audit the number without reading SQL. Viewers get the answer, the table and the SQL, not the agents' workings.
- **Clarify, don't guess.** "delivery" maps to delivery days or on-time rate; "performance" to three metrics.
  The planner returns options, the UI renders chips, the follow-up is merged with the pending question.
- **Relative time against an as-of date** (2018-08-31, the last complete month): "last quarter" is 2018-Q2, YoY
  on an explicit year compares full years, YoY on "this year" compares year-to-date windows. The answer says what
  it resolved to.
- **Masking is three layers, not one.** A viewer's SQL has masked columns replaced on the AST before it runs, the
  rows are post-filtered after, and the prompts tell the agents not to describe them. The console and the chat
  share all three.
- **Score the returned rows.** The compiler matched all 50 reference results among 60 development questions.
  The full assistant matched 44 of 50 in run 4 and 50 of 50 in run 6 after the critic stopped rewriting compiled SQL.
  Of the 50 [held-out questions](#held-out-questions), 45 had reference SQL. The compiler matched 22 of 45 (49%)
  and the assistant matched 43 of 45 (96%) in run 7.
- **A2A as a first-class surface.** `reporting_agent.py` has no database access; it only has the Agent Card.

## Deploy

**API on Render (free tier).** render.com → New → Blueprint → this repo; paste your OpenAI key into `LLM_API_KEY`
(everything else is pre-filled). The image builds the Olist warehouse from the committed zip at build time.
`python scripts/smoke_live.py https://<service>.onrender.com` checks health, three questions, a clarification
round trip and the agent card. Free-tier services sleep after 15 idle minutes; the UI polls `/healthz` for up to
90 s while the server wakes and answers from the pre-computed bundle meanwhile. The API binds its port at once and
builds the copilot in the background (`/healthz` answers 503 `starting` until then); the first start on a fresh
database loads the warehouse with `COPY`, profiles the columns and embeds the chunks, and caches the last two,
so later cold starts take seconds. A warehouse built for an older schema is detected by version and rebuilt. A start
that fails is reported as 503 `failed` with the kind of error only (its class name): the message and traceback, which
can name a host, a user or a key, go to the server log, credentials masked, and never into a public answer.
Public-exposure controls set by
the blueprint: 6 questions/minute and 25/day per visitor (hashed IP), 300 model-backed answers/day site-wide,
`/runs` behind `ADMIN_TOKEN`.

**Kubernetes restart test.** The [CI check](deploy/k8s/check.sh) starts two API replicas in a temporary kind cluster.
It uses two `/chat` requests to confirm that both replicas share a Redis cache. A separate client calls
[`/healthz`](deploy/k8s/checks/probe-pod.yaml) before, during and after the rolling restart. In the
[17 December 2026 run](https://github.com/wenjun78/bicopilot/actions/runs/50082100533/job/154405357602),
all **558 health checks** returned HTTP 200. The count covers endpoint availability during this test.
See [the Kubernetes notes](deploy/k8s/README.md) for the setup and limits.

**Deploying on push**: `.github/workflows/deploy.yml` calls the service's private Deploy Hook on every push to `main`
once the `RENDER_DEPLOY_HOOK` repository secret is set (Render → service → Settings → Deploy Hook). Without the
secret it logs a warning and does nothing.

**Automatic revision check.** After the deploy hook runs, [Deploy](.github/workflows/deploy.yml) polls the
`commit` field in `/healthz` until Render serves the pushed commit or a later commit containing it.
This step uses `--revision-only` and makes no model calls. The
[17 December 2026 check](https://github.com/wenjun78/bicopilot/actions/runs/50082100514) verified commit `6f974b1`.

**Separate live query check.** The [smoke test](.github/workflows/live-smoke.yml) runs manually or when its workflow
or [script](scripts/check_live_queries.py) changes on `main`. By default it verifies the revision, then compares
two live answers with reference SQL. It rejects fallback answers and requires at least one fresh response.
The [14 December 2026 run](https://github.com/wenjun78/bicopilot/actions/runs/49319341065) matched both results
with two fresh model responses.

**What an error may say**: `src/bicopilot/disclosure.py` decides it, for three audiences.

- *A public answer* names the kind of error and a fixed sentence about it, never the exception's own text, because
  a driver or a provider writes that text out of configuration (a host, a user, an account id, a key). So the
  last-resort 500 of `/chat` reads `copilot failed: <ErrorType> (the details are in the server log)`;
  `fallback_error` after a model failure reads like `RateLimitError: the model provider is limiting requests (rate
  limit or quota)`, with the `fake (fallback)` label and the note in the answer unchanged; a skipped exploration in
  the trace and an attachment a parser could not read are reported the same way.
- *A database's complaint about a statement* (`no such column: x`) is the one driver text that is shown: the SQL
  console and the repair loop need it. A complaint about the connection is replaced by `the warehouse could not be
  reached`, and configured hosts, users and credentials are masked in whatever is shown.
- *The server log* keeps the whole error, message and traceback, with credentials masked: passwords in URLs and
  in `key=value` pairs, `Authorization` headers, key-shaped strings, and every credential the settings hold. The
  mask is on the application's logger and on uvicorn's error logger. Hosts, user names and account ids stay in the
  log. What the mask does not reach is listed under [Limits](#limits).

**Static copy in the portfolio**: the same UI build (`cd web && VITE_BASE=/portfolio/bi-copilot/ VITE_API_URL=https://bicopilot.onrender.com npm run build`)
is copied into the portfolio site at `wenjun78.github.io/portfolio/bi-copilot/`. It talks to the Render API; without a
reachable API it serves the pre-computed bundle (chat only), while the SQL console, dictionary and attachments need
the live API.

## Repository map

```
semantic/        metrics.yaml (the contract), glossary.md (RAG chunks), dictionary.yaml (column meanings)
data/            schema.sql, build_olist.py, raw/olist.zip (source, CC BY-NC-SA 4.0), csv/ (built)
src/bicopilot/   config, db (versioned warehouse, COPY loads), semantic (resolver, compiler, method detail),
                 dictionary, retrieval, rerank, tools, cache, limits, access, export, attachments, sqlguard, llm,
                 prompts, service, api, a2a, analytics, usage (tokens, cost), perf (latency report),
                 tracing (Langfuse), evaluation (result comparison, DeepEval scoring, report),
                 disclosure (what an error may say in an answer; credentials masked in the log)
src/bicopilot/agents/  state, planner, sql_agent, analyst, grounded (answers from rows), graph (supervisor)
agents/          reporting_agent.py (second agent, talks A2A)
eval/            questions.jsonl, run.py (deterministic gate), llm_eval.py (model path, judged), export_demo.py
tests/           103 tests
web/             React UI (Vite): App, ResultView, MethodPanel, SqlConsole, DictionaryView, SchemaMap, ExportMenu.
                 web/dist is served by the API at /
admin/           Authenticated analytics dashboard UI (HTML, CSS, JavaScript)
deploy/k8s/      Kubernetes manifests (kustomize), check.sh (what CI verifies on a kind cluster)
deploy/langfuse/ self-hosted Langfuse (Docker Compose), up.sh, check.py (what CI verifies: every trace read back)
experiments/olist-model-lab/  the model lab, apart from the application: train.py (LoRA, QLoRA), serve.py (vLLM),
                 report.py, its own requirements.txt and unit tests, results/ (the published run)
```


## Render blueprint and private owner analytics

The following describes **settings committed in [render.yaml](render.yaml), not a verified snapshot of live Render environment variables**. Values changed in Render's Environment tab take precedence. Open `/healthz` to inspect the running LLM implementation, retrieval backend, and SQL dialect; the health endpoint does **not** expose the configured model ID, credentials, or database URL.

| Area | Configuration in the Render Blueprint |
|---|---|
| Application | [bicopilot.onrender.com](https://bicopilot.onrender.com/) · Docker/FastAPI serving React · Singapore · free web service |
| LLM | `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-5.6-sol`, `LLM_REASONING_EFFORT=low` |
| Credentials | `LLM_API_KEY` supplied privately in Render; the same OpenAI key is used for model calls and OpenAI embeddings |
| Retrieval | `EMBEDDING_PROVIDER=openai`; embedding model default `text-embedding-3-small`; `RERANKER=llm` |
| Vector storage | `VECTOR_BACKEND=pgvector` when connected to a compatible PostgreSQL database; otherwise in-memory vector retrieval |
| Warehouse and run history | `DATABASE_URL` optional: bundled SQLite (Olist warehouse built into the image) works without Neon; PostgreSQL can persist run and visitor records |
| Cache | `CACHE_URL=memory` (process-local cache) |
| Traffic limits | 6 questions per minute and 25 per day per client, plus 300 non-cached model requests per UTC day site-wide |
| Security | `ADMIN_TOKEN` and `SECRET_SALT` generated by the Blueprint; `CORS_ORIGINS=https://wenjun78.github.io`; one trusted reverse-proxy hop |
| Fallback | A model failure can trigger the **labelled deterministic compiler**; a successful fallback is not proof of a successful OpenAI invocation |

A model name in the Blueprint is a *requested* model, not proof that the provider accepted it or that the model produced a specific answer. Confirm the model is available to the API project and check live request traces for `llm`, error/fallback labels, and test outcomes. The app's default **no-key local** settings instead use a deterministic fake LLM, hash embeddings, lexical reranking, SQLite, and in-memory vectors.

### Admin dashboard and visitor telemetry

- **Dashboard:** [https://bicopilot.onrender.com/admin](https://bicopilot.onrender.com/admin). The HTML login screen is accessible publicly, but data endpoints require the `ADMIN_TOKEN` from Render → Environment. The dashboard holds the entered token only in the current browser tab's JavaScript memory; do not publish or commit it.
- **Protected APIs:** `GET /admin/api/overview?days=7|30|90` for trends, counts, referrers, and status metrics; `GET /runs?limit=100` and `GET /runs/{id}` for recorded questions and traces. They require `Authorization: Bearer <ADMIN_TOKEN>`; when the token is unset, admin data requests fail closed.
- **Recorded data:** `copilot_runs` stores submitted questions, answers, SQL, status, timestamps, session ID, execution duration, and trace. `copilot_visits` stores page-load events, timestamps, referral hostname, session ID, and a salted hash of a browser-generated identifier. The app does not store visitors' names or raw IP addresses in those analytics tables.
- **Dashboard metrics:** Approximate unique browsers, page views, questions, answered requests, cached requests, response time, traffic sources, recent visits, and daily activity. Browser identifiers are **not verified individual people**, and static/offline demo answers do not generate backend question records.
- **Persistence:** SQLite runs locally or without a Neon connection, but logs on Render's ephemeral filesystem may disappear after redeployment or restart. For durable history, create a **separate `bicopilot` database in the same Neon project as Ask WJ**, then configure BI Copilot's `DATABASE_URL` with `postgresql+psycopg://...`. Existing local SQLite logs are not migrated automatically.
- **Verification:** The dashboard was implemented in `admin/`, `src/bicopilot/analytics.py`, `src/bicopilot/api.py`, and the React pageview client. CI tests cover the dashboard and access controls; **successful CI does not itself confirm the latest commit is deployed on Render**. A 404 on `/admin` indicates the running service is not serving the route.

## Limits

- One company's data, one currency, 2016-2018; relative periods are pinned to the as-of date, so "this year" is 2018.
- The compiler covers breakdowns, filters, time, top-N and YoY/QoQ on one base table; cross-base questions pivot
  through the orders join, and anything beyond that is left to the model path.
- Review text is Portuguese; only category names are translated. Images need a vision-capable model key.
- Olist's licence is non-commercial (CC BY-NC-SA 4.0); this is a portfolio project.
- The credential mask on the server log is on two loggers, `bicopilot` and `uvicorn.error`, and nowhere else. A
  library that logs through its own logger (SQLAlchemy's pool, the Langfuse and OpenAI clients, httpx) is not
  masked: what it reports at WARNING or above reaches the server log as the library wrote it. So does a logger
  named below `bicopilot` (`bicopilot.x`), and anything printed to stderr outside logging. The mask knows the
  usual shapes of a credential and the values in the settings, not every format.
- With Langfuse tracing on, a step that fails sends the error's own text to the Langfuse project, unmasked: the
  SDK records it as the observation's status message. The hooks the SDK (5.x) has for this, `mask` for inputs,
  outputs and metadata and `mask_otel_spans` for a span's raw attributes, are not used here. Tracing is off unless
  both Langfuse keys are set; treat the Langfuse project as something only the operator reads.

## License

Code: MIT, (c) wjun78. Data: Olist, CC BY-NC-SA 4.0 (see `data/raw/olist.zip`).
