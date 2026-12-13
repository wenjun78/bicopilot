# LLM evaluation report

- Date: 2026-12-13 13:38 UTC
- Run: GitHub Actions, [LLM evaluation run 6](https://github.com/wenjun78/bicopilot/actions/runs/49116234642), commit `7d20120`
- Model: `gpt-5.6-sol` on api.openai.com, reasoning effort `low`
- Judge: `gpt-5.6-sol` via DeepEval 4.3.7
- Prices: $5 in, $30 out per million tokens, applied to every token (cached-input discounts are not applied)
- Retrieval: embeddings `openai`, reranker `llm`
- Warehouse: `sqlite`, vector backend `memory`, as-of 2018-08-31
- Tracing: langfuse, session `llm-eval-20261213-1338`
- Questions: 60 (50 with gold SQL)
- **Execution accuracy: 100.0%** - status accuracy: 100.0% - needed a repair loop: 0

## Answer quality (judged, pass at 0.70)

| metric | answers scored | mean score | pass rate | judge errors |
|---|---|---|---|---|
| Answer correctness | 50 | 0.97 | 94.0% | 0 |
| Faithfulness | 50 | 0.98 | 98.0% | 0 |
| Answer relevancy | 50 | 0.99 | 100.0% | 0 |

## Latency, tokens and cost

- Questions: 60 (0 served from cache and left out below; 0 fell back to the deterministic compiler)
- **Latency: p50 4.5 s, p95 7.4 s** (mean 4.7 s, max 8.8 s) over 60 questions
- **Cost per question: $0.0176** - model calls 1.9, tokens in 1,714, tokens out 302 (means)

| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |
|---|---|---|---|---|---|---|---|---|
| model, fast path | 50 | 5.1 s | 7.4 s | 5.2 s | 2.0 | 1,762 | 343 | $0.0191 |
| no SQL (greeting, clarification, refusal) | 10 | 1.8 s | 3.6 s | 2.1 s | 1.3 | 1,476 | 98 | $0.0103 |

Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.

## Tracing

- Langfuse 4.97.0 at `localhost:3000` (self-hosted, started beside this evaluation), session `llm-eval-20261213-1338`, environment `eval`
- Read back through its API: 60 traces, 2,450 observations, 113 model calls, 102,855 tokens in, 18,107 tokens out
- This run's own count: 60 questions, 113 model calls, 102,855 tokens in, 18,107 tokens out
- The two counts of model calls and tokens agree.
- Cost as Langfuse priced those calls: $1.0297 (the cost per question above uses the prices stated at the top, applied to every token)

## Execution accuracy by tag

| tag | n | execution accuracy |
|---|---|---|
| bottom | 2 | 100% |
| breakdown | 16 | 100% |
| compare | 6 | 100% |
| filter | 3 | 100% |
| kpi | 10 | 100% |
| percent | 13 | 100% |
| pivot | 4 | 100% |
| relative | 6 | 100% |
| topn | 10 | 100% |
| trend | 8 | 100% |
| ytd | 2 | 100% |

## Questions

| # | question | expected | got | exec | answer correctness | faithfulness | answer relevancy | ms | detail |
|---|---|---|---|---|---|---|---|---|---|
| 1 | total revenue 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3239 |  |
| 2 | how many orders last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6167 |  |
| 3 | average order value 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3900 |  |
| 4 | how many customers in SP last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6242 |  |
| 5 | average review score | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5083 |  |
| 6 | on-time delivery rate 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3622 |  |
| 7 | cancellation rate | answered | answered | yes | 1.00 | 0.00 | 1.00 | 5103 |  |
| 8 | freight ratio in the North | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3635 |  |
| 9 | revenue last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3774 |  |
| 10 | average delivery days in 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3198 |  |
| 11 | revenue by state 2017 | answered | answered | yes | 0.50 | 1.00 | 1.00 | 7708 |  |
| 12 | revenue by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5921 |  |
| 13 | revenue by category group 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6907 |  |
| 14 | orders by payment type | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4423 |  |
| 15 | average review score by category group | answered | answered | yes | 1.00 | 1.00 | 0.92 | 6409 |  |
| 16 | on-time delivery rate by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4098 |  |
| 17 | late delivery rate by seller state 2018 | answered | answered | yes | 0.40 | 1.00 | 0.90 | 6016 |  |
| 18 | freight ratio by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4456 |  |
| 19 | cancellation rate by payment type | answered | answered | yes | 1.00 | 0.86 | 1.00 | 8765 |  |
| 20 | aov by customer type | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4458 |  |
| 21 | repeat customer rate by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5184 |  |
| 22 | average installments by payment type | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3825 |  |
| 23 | items sold by category group 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6827 |  |
| 24 | low review rate by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4201 |  |
| 25 | customers by category group | answered | answered | yes | 1.00 | 1.00 | 0.85 | 4980 |  |
| 26 | orders by status | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5499 |  |
| 27 | top 5 categories by revenue last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4114 |  |
| 28 | top 10 states by revenue 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4961 |  |
| 29 | top 5 sellers by revenue | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4086 |  |
| 30 | bottom 5 categories by average review score | answered | answered | yes | 1.00 | 1.00 | 0.80 | 4767 |  |
| 31 | worst 5 states by late delivery rate | answered | answered | yes | 1.00 | 1.00 | 1.00 | 7449 |  |
| 32 | top 3 regions by customers 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3234 |  |
| 33 | top 10 cities by orders | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4009 |  |
| 34 | top 5 categories by freight ratio | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4021 |  |
| 35 | top 5 seller states by items sold | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3663 |  |
| 36 | lowest 3 regions by on-time delivery rate | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5349 |  |
| 37 | monthly revenue trend in 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 7189 |  |
| 38 | revenue by quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6230 |  |
| 39 | orders by year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4169 |  |
| 40 | monthly orders 2017 | answered | answered | yes | 0.60 | 1.00 | 1.00 | 5424 |  |
| 41 | average review score by month 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 7161 |  |
| 42 | late delivery rate by month 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4231 |  |
| 43 | customers by quarter 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5837 |  |
| 44 | monthly freight ratio in the Northeast 2018 | answered | answered | yes | 1.00 | 1.00 | 0.91 | 6015 |  |
| 45 | revenue by region year over year 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6372 |  |
| 46 | orders this quarter vs last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5192 |  |
| 47 | revenue in SP vs last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3929 |  |
| 48 | average review score by region yoy | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6297 |  |
| 49 | items sold by category group 2018 Q2 quarter over quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5862 |  |
| 50 | customers by payment type compared to last year 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 7353 |  |
| 51 | what is the delivery performance | clarify | clarify |  |  |  |  | 2417 |  |
| 52 | how is growth by region | clarify | clarify |  |  |  |  | 3725 |  |
| 53 | show me satisfaction by state | clarify | clarify |  |  |  |  | 2726 |  |
| 54 | breakdown by region | clarify | clarify |  |  |  |  | 2976 |  |
| 55 | how is delivery by region | clarify | clarify |  |  |  |  | 3508 |  |
| 56 | what's the weather in Sao Paulo | refused | refused |  |  |  |  | 1260 |  |
| 57 | write me a poem about boletos | refused | refused |  |  |  |  | 1227 |  |
| 58 | hello | greeting | greeting |  |  |  |  | 1059 |  |
| 59 | what metrics can you answer | meta | meta |  |  |  |  | 1151 |  |
| 60 | which column tells me if an order was late | meta | meta |  |  |  |  | 1026 |  |
