# LLM evaluation report

- Date: 2026-12-12 02:19 UTC
- Run: GitHub Actions, [LLM evaluation run 4](https://github.com/wenjun78/bicopilot/actions/runs/48918388804), commit `a7260ec`
- Model: `gpt-5.6-sol` on api.openai.com, reasoning effort `low`
- Judge: `gpt-5.6-sol` via DeepEval 4.3.7
- Prices: $5 in, $30 out per million tokens, applied to every token (cached-input discounts are not applied)
- Retrieval: embeddings `openai`, reranker `llm`
- Warehouse: `sqlite`, vector backend `memory`, as-of 2018-08-31
- Tracing: off
- Questions: 60 (50 with gold SQL)
- **Execution accuracy: 88.0%** - status accuracy: 100.0% - needed a repair loop: 17

## Answer quality (judged, pass at 0.70)

| metric | answers scored | mean score | pass rate | judge errors |
|---|---|---|---|---|
| Answer correctness | 50 | 0.82 | 66.0% | 0 |
| Faithfulness | 50 | 0.99 | 100.0% | 0 |
| Answer relevancy | 50 | 0.94 | 96.0% | 0 |

## Latency, tokens and cost

- Questions: 60 (0 served from cache and left out below; 0 fell back to the deterministic compiler)
- **Latency: p50 5.8 s, p95 16.9 s** (mean 7.6 s, max 19.7 s) over 60 questions
- **Cost per question: $0.0312** - model calls 2.7, tokens in 2,661, tokens out 595 (means)

| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |
|---|---|---|---|---|---|---|---|---|
| model, fast path | 50 | 6.5 s | 17.1 s | 8.7 s | 3.0 | 2,898 | 695 | $0.0353 |
| no SQL (greeting, clarification, refusal) | 10 | 1.7 s | 4.2 s | 2.1 s | 1.3 | 1,476 | 94 | $0.0102 |

Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.

## Execution accuracy by tag

| tag | n | execution accuracy |
|---|---|---|
| bottom | 2 | 50% |
| breakdown | 16 | 94% |
| compare | 6 | 100% |
| filter | 3 | 100% |
| kpi | 10 | 100% |
| percent | 13 | 85% |
| pivot | 4 | 50% |
| relative | 6 | 100% |
| topn | 10 | 90% |
| trend | 8 | 50% |
| ytd | 2 | 100% |

## Questions

| # | question | expected | got | exec | answer correctness | faithfulness | answer relevancy | ms | detail |
|---|---|---|---|---|---|---|---|---|---|
| 1 | total revenue 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4013 |  |
| 2 | how many orders last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 13365 |  |
| 3 | average order value 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 14551 |  |
| 4 | how many customers in SP last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3799 |  |
| 5 | average review score | answered | answered | yes | 1.00 | 1.00 | 0.50 | 3656 |  |
| 6 | on-time delivery rate 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 12702 |  |
| 7 | cancellation rate | answered | answered | yes | 1.00 | 1.00 | 1.00 | 10921 |  |
| 8 | freight ratio in the North | answered | answered | yes | 1.00 | 1.00 | 0.67 | 3628 |  |
| 9 | revenue last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3232 |  |
| 10 | average delivery days in 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 2984 |  |
| 11 | revenue by state 2017 | answered | answered | yes | 0.40 | 1.00 | 1.00 | 10047 |  |
| 12 | revenue by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6213 |  |
| 13 | revenue by category group 2018 | answered | answered | yes | 0.50 | 1.00 | 0.92 | 9585 |  |
| 14 | orders by payment type | answered | answered | yes | 1.00 | 1.00 | 0.91 | 17327 |  |
| 15 | average review score by category group | answered | answered | yes | 0.60 | 1.00 | 0.91 | 6959 |  |
| 16 | on-time delivery rate by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4537 |  |
| 17 | late delivery rate by seller state 2018 | answered | answered | NO | 0.60 | 1.00 | 1.00 | 16734 | row mismatch ('MA', 19.02) vs ('MA', 19.4) |
| 18 | freight ratio by region | answered | answered | yes | 1.00 | 1.00 | 0.82 | 11363 |  |
| 19 | cancellation rate by payment type | answered | answered | yes | 1.00 | 1.00 | 0.83 | 4661 |  |
| 20 | aov by customer type | answered | answered | yes | 0.90 | 0.75 | 1.00 | 4444 |  |
| 21 | repeat customer rate by region | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5890 |  |
| 22 | average installments by payment type | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3422 |  |
| 23 | items sold by category group 2018 | answered | answered | yes | 0.60 | 1.00 | 1.00 | 19407 |  |
| 24 | low review rate by region | answered | answered | yes | 0.90 | 1.00 | 1.00 | 3835 |  |
| 25 | customers by category group | answered | answered | yes | 0.60 | 1.00 | 0.83 | 4871 |  |
| 26 | orders by status | answered | answered | yes | 0.70 | 1.00 | 0.82 | 6281 |  |
| 27 | top 5 categories by revenue last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5723 |  |
| 28 | top 10 states by revenue 2018 | answered | answered | yes | 0.50 | 1.00 | 1.00 | 19701 |  |
| 29 | top 5 sellers by revenue | answered | answered | yes | 0.50 | 1.00 | 0.89 | 4696 |  |
| 30 | bottom 5 categories by average review score | answered | answered | NO | 0.20 | 0.83 | 0.71 | 13232 | row mismatch ('pc_gamer', 3.12) vs ('diapers_and_hygiene', 3 |
| 31 | worst 5 states by late delivery rate | answered | answered | yes | 1.00 | 1.00 | 1.00 | 14219 |  |
| 32 | top 3 regions by customers 2017 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5792 |  |
| 33 | top 10 cities by orders | answered | answered | yes | 0.50 | 1.00 | 0.89 | 12457 |  |
| 34 | top 5 categories by freight ratio | answered | answered | yes | 1.00 | 0.90 | 0.90 | 4981 |  |
| 35 | top 5 seller states by items sold | answered | answered | yes | 1.00 | 1.00 | 0.91 | 6417 |  |
| 36 | lowest 3 regions by on-time delivery rate | answered | answered | yes | 1.00 | 1.00 | 0.71 | 4461 |  |
| 37 | monthly revenue trend in 2018 | answered | answered | yes | 0.80 | 1.00 | 1.00 | 6510 |  |
| 38 | revenue by quarter | answered | answered | NO | 0.50 | 1.00 | 1.00 | 14404 | row mismatch ('2018-Q3', 1706530.1) vs ('2016-Q3', 134.97) |
| 39 | orders by year | answered | answered | NO | 1.00 | 1.00 | 1.00 | 14376 | row mismatch (2018, 52783) vs (2016, 267) |
| 40 | monthly orders 2017 | answered | answered | yes | 0.50 | 1.00 | 1.00 | 8107 |  |
| 41 | average review score by month 2018 | answered | answered | yes | 0.60 | 1.00 | 0.73 | 16876 |  |
| 42 | late delivery rate by month 2018 | answered | answered | NO | 0.60 | 1.00 | 1.00 | 14874 | row mismatch ('2018-08', 6.19) vs ('2018-01', 5.7) |
| 43 | customers by quarter 2018 | answered | answered | NO | 1.00 | 1.00 | 1.00 | 15726 | row mismatch ('2018-Q3', 12373) vs ('2018-Q1', 20211) |
| 44 | monthly freight ratio in the Northeast 2018 | answered | answered | yes | 0.50 | 1.00 | 1.00 | 5744 |  |
| 45 | revenue by region year over year 2018 | answered | answered | yes | 0.60 | 1.00 | 1.00 | 7928 |  |
| 46 | orders this quarter vs last quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5498 |  |
| 47 | revenue in SP vs last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4288 |  |
| 48 | average review score by region yoy | answered | answered | yes | 0.90 | 1.00 | 1.00 | 5031 |  |
| 49 | items sold by category group 2018 Q2 quarter over quarter | answered | answered | yes | 0.50 | 1.00 | 1.00 | 8289 |  |
| 50 | customers by payment type compared to last year 2018 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6495 |  |
| 51 | what is the delivery performance | clarify | clarify |  |  |  |  | 1732 |  |
| 52 | how is growth by region | clarify | clarify |  |  |  |  | 4882 |  |
| 53 | show me satisfaction by state | clarify | clarify |  |  |  |  | 1979 |  |
| 54 | breakdown by region | clarify | clarify |  |  |  |  | 3389 |  |
| 55 | how is delivery by region | clarify | clarify |  |  |  |  | 2989 |  |
| 56 | what's the weather in Sao Paulo | refused | refused |  |  |  |  | 1656 |  |
| 57 | write me a poem about boletos | refused | refused |  |  |  |  | 1002 |  |
| 58 | hello | greeting | greeting |  |  |  |  | 1087 |  |
| 59 | what metrics can you answer | meta | meta |  |  |  |  | 1399 |  |
| 60 | which column tells me if an order was late | meta | meta |  |  |  |  | 986 |  |
