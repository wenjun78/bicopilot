# LLM evaluation report

- Date: 2026-12-12 02:14 UTC
- Run: GitHub Actions, [LLM evaluation run 3](https://github.com/wenjun78/bicopilot/actions/runs/48917837320), commit `a7260ec`
- Model: `gpt-5.6-sol` on api.openai.com, reasoning effort `low`
- Judge: `gpt-5.6-sol` via DeepEval 4.3.7
- Prices: $5 in, $30 out per million tokens, applied to every token (cached-input discounts are not applied)
- Retrieval: embeddings `openai`, reranker `llm`
- Warehouse: `sqlite`, vector backend `memory`, as-of 2018-08-31
- Tracing: off
- Questions: 10 (10 with gold SQL)
- **Execution accuracy: 100.0%** - status accuracy: 100.0% - needed a repair loop: 3

## Answer quality (judged, pass at 0.70)

| metric | answers scored | mean score | pass rate | judge errors |
|---|---|---|---|---|
| Answer correctness | 10 | 1.00 | 100.0% | 0 |
| Faithfulness | 10 | 0.93 | 90.0% | 0 |
| Answer relevancy | 10 | 0.91 | 90.0% | 0 |

## Latency, tokens and cost

- Questions: 10 (0 served from cache and left out below; 0 fell back to the deterministic compiler)
- **Latency: p50 4.9 s, p95 14.3 s** (mean 7.0 s, max 15.8 s) over 10 questions
- **Cost per question: $0.0237** - model calls 2.9, tokens in 2,229, tokens out 418 (means)

| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |
|---|---|---|---|---|---|---|---|---|
| model, fast path | 10 | 4.9 s | 14.3 s | 7.0 s | 2.9 | 2,229 | 418 | $0.0237 |

Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.

## Execution accuracy by tag

| tag | n | execution accuracy |
|---|---|---|
| filter | 2 | 100% |
| kpi | 10 | 100% |
| percent | 3 | 100% |
| relative | 3 | 100% |

## Questions

| # | question | expected | got | exec | answer correctness | faithfulness | answer relevancy | ms | detail |
|---|---|---|---|---|---|---|---|---|---|
| 1 | total revenue 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5567 |  |
| 2 | how many orders last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 12468 |  |
| 3 | average order value 2018 | answered | answered | yes | 1.00 | 0.33 | 1.00 | 6995 |  |
| 4 | how many customers in SP last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3628 |  |
| 5 | average review score | answered | answered | yes | 1.00 | 1.00 | 0.33 | 4274 |  |
| 6 | on-time delivery rate 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 15762 |  |
| 7 | cancellation rate | answered | answered | yes | 1.00 | 1.00 | 0.75 | 10426 |  |
| 8 | freight ratio in the North | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3940 |  |
| 9 | revenue last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3443 |  |
| 10 | average delivery days in 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3252 |  |
