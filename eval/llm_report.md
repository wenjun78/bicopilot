# LLM evaluation report

- Date: 2026-12-13 12:39 UTC
- Run: GitHub Actions, [LLM evaluation run 5](https://github.com/wenjun78/bicopilot/actions/runs/49110411006), commit `ed72333`
- Model: `gpt-5.6-sol` on api.openai.com, reasoning effort `low`
- Judge: none (--no-judge)
- Prices: $5 in, $30 out per million tokens, applied to every token (cached-input discounts are not applied)
- Retrieval: embeddings `openai`, reranker `llm`
- Warehouse: `sqlite`, vector backend `memory`, as-of 2018-08-31
- Tracing: langfuse, session `llm-eval-20261213-1239`
- Questions: 10 (10 with gold SQL)
- **Execution accuracy: 100.0%** - status accuracy: 100.0% - needed a repair loop: 4

## Latency, tokens and cost

- Questions: 10 (0 served from cache and left out below; 0 fell back to the deterministic compiler)
- **Latency: p50 4.0 s, p95 13.8 s** (mean 7.1 s, max 14.7 s) over 10 questions
- **Cost per question: $0.0270** - model calls 3.2, tokens in 2,564, tokens out 474 (means)

| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |
|---|---|---|---|---|---|---|---|---|
| model, fast path | 10 | 4.0 s | 13.8 s | 7.1 s | 3.2 | 2,564 | 474 | $0.0270 |

Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.

## Tracing

- Langfuse 4.97.0 at `localhost:3000` (self-hosted, started beside this evaluation), session `llm-eval-20261213-1239`, environment `eval`
- Read back through its API: 10 traces, 626 observations, 32 model calls, 25,636 tokens in, 4,743 tokens out
- This run's own count: 10 questions, 32 model calls, 25,636 tokens in, 4,743 tokens out
- The two counts of model calls and tokens agree.
- Cost as Langfuse priced those calls: $0.2794 (the cost per question above uses the prices stated at the top, applied to every token)

## Execution accuracy by tag

| tag | n | execution accuracy |
|---|---|---|
| filter | 2 | 100% |
| kpi | 10 | 100% |
| percent | 3 | 100% |
| relative | 3 | 100% |

## Questions

| # | question | expected | got | exec | ms | detail |
|---|---|---|---|---|---|---|
| 1 | total revenue 2017 | answered | answered | yes | 3460 |  |
| 2 | how many orders last quarter | answered | answered | yes | 12398 |  |
| 3 | average order value 2018 | answered | answered | yes | 12704 |  |
| 4 | how many customers in SP last year | answered | answered | yes | 10217 |  |
| 5 | average review score | answered | answered | yes | 3709 |  |
| 6 | on-time delivery rate 2018 | answered | answered | yes | 14689 |  |
| 7 | cancellation rate | answered | answered | yes | 3373 |  |
| 8 | freight ratio in the North | answered | answered | yes | 4050 |  |
| 9 | revenue last month | answered | answered | yes | 2755 |  |
| 10 | average delivery days in 2017 | answered | answered | yes | 3942 |  |
