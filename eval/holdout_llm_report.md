# LLM evaluation report

- Date: 2026-12-16 21:42 UTC
- Run: GitHub Actions, [LLM evaluation run 7](https://github.com/wenjun78/bicopilot/actions/runs/49911664935), commit `768e810`
- Model: `gpt-5.6-sol` on api.openai.com, reasoning effort `low`
- Judge: `gpt-5.6-sol` via DeepEval 4.3.7
- Prices: $5 in, $30 out per million tokens, applied to every token (cached-input discounts are not applied)
- Retrieval: embeddings `openai`, reranker `llm`
- Warehouse: `sqlite`, vector backend `memory`, as-of 2018-08-31
- Tracing: langfuse, session `llm-eval-20261216-2142`
- Question set: `eval/holdout.jsonl`
- Questions: 50 (45 with gold SQL)
- **Execution accuracy: 95.6%** - status accuracy: 100.0% - needed a repair loop: 3

## Answer quality (judged, pass at 0.70)

| metric | answers scored | mean score | pass rate | judge errors |
|---|---|---|---|---|
| Answer correctness | 45 | 0.91 | 86.7% | 0 |
| Faithfulness | 45 | 1.00 | 100.0% | 0 |
| Answer relevancy | 45 | 0.96 | 95.6% | 0 |

## Latency, tokens and cost

- Questions: 50 (0 served from cache and left out below; 0 fell back to the deterministic compiler)
- **Latency: p50 15.0 s, p95 21.3 s** (mean 12.4 s, max 36.9 s) over 50 questions
- **Cost per question: $0.0629** - model calls 5.5, tokens in 7,875, tokens out 785 (means)

| path | questions | p50 | p95 | mean | model calls | tokens in | tokens out | cost per question |
|---|---|---|---|---|---|---|---|---|
| model, full agent path | 27 | 17.1 s | 21.5 s | 17.7 s | 8.2 | 12,596 | 1,097 | $0.0959 |
| model, fast path | 18 | 5.6 s | 16.6 s | 7.1 s | 2.4 | 2,623 | 500 | $0.0281 |
| no SQL (greeting, clarification, refusal) | 5 | 1.3 s | 4.3 s | 2.4 s | 1.4 | 1,284 | 122 | $0.0101 |

Latency is wall-clock time for the whole question, database included. Tokens are what the endpoint reported for the agents' model calls; embedding calls are not counted. Cost is those tokens at the prices in `LLM_PRICE_INPUT_PER_MTOK` and `LLM_PRICE_OUTPUT_PER_MTOK`; cached-input discounts are not applied.

## Tracing

- Langfuse 4.97.0 at `localhost:3000` (self-hosted, started beside this evaluation), session `llm-eval-20261216-2142`, environment `eval`
- Read back through its API: 50 traces, 3,292 observations, 273 model calls, 393,733 tokens in, 39,240 tokens out
- This run's own count: 50 questions, 273 model calls, 393,733 tokens in, 39,240 tokens out
- The two counts of model calls and tokens agree.
- Cost as Langfuse priced those calls: $2.9692 (the cost per question above uses the prices stated at the top, applied to every token)

## Execution accuracy by tag

| tag | n | execution accuracy |
|---|---|---|
| beyond | 15 | 100% |
| bottom | 1 | 100% |
| breakdown | 16 | 100% |
| combo | 15 | 100% |
| compare | 4 | 50% |
| filter | 14 | 100% |
| kpi | 13 | 100% |
| percent | 2 | 100% |
| phrasing | 15 | 87% |
| range | 3 | 100% |
| relative | 12 | 100% |
| seller | 1 | 100% |
| threshold | 3 | 100% |
| topn | 7 | 100% |
| trend | 5 | 100% |
| two-metrics | 2 | 100% |

## Questions

| # | question | expected | got | exec | answer correctness | faithfulness | answer relevancy | ms | detail |
|---|---|---|---|---|---|---|---|---|---|
| 101 | freight ratio last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3922 |  |
| 102 | active sellers last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4136 |  |
| 103 | low review rate last year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 3650 |  |
| 104 | freight revenue by region 2018 Q1 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6869 |  |
| 105 | orders by category group 2017 Q4 | answered | answered | yes | 1.00 | 1.00 | 1.00 | 9795 |  |
| 106 | average order value by weekday this year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 6701 |  |
| 107 | payment value by state last month | answered | answered | yes | 0.50 | 1.00 | 1.00 | 7052 |  |
| 108 | average review score by state March 2018 | answered | answered | yes | 0.40 | 1.00 | 0.89 | 13409 |  |
| 109 | top 3 products by revenue last month | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4079 |  |
| 110 | bottom 5 category groups by orders placed | answered | answered | yes | 1.00 | 1.00 | 0.75 | 5558 |  |
| 111 | top 10 states by average installments | answered | answered | yes | 1.00 | 1.00 | 1.00 | 4368 |  |
| 112 | average delivery days by quarter 2018 in the Center-West | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5614 |  |
| 113 | cancellation rate by quarter for repeat customers | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5260 |  |
| 114 | items sold by customer type 2018 Q2 year over year | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5652 |  |
| 115 | repeat customer rate by payment type 2018 Q2 quarter over quarter | answered | answered | yes | 1.00 | 1.00 | 1.00 | 5438 |  |
| 116 | How many orders did repeat customers place in 2017, counting every status? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 14823 |  |
| 117 | Of the orders repeat customers placed last month, what percentage was delivered late? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 18244 |  |
| 118 | On average, how many items are in an order from customers in Mato Grosso? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 15139 |  |
| 119 | For orders placed last month, what share of customers were repeat buyers on each day of the week? | answered | answered | yes | 0.90 | 1.00 | 1.00 | 21912 |  |
| 120 | How much freight did we charge last month for each payment method? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 15635 |  |
| 121 | How long did deliveries take on average in each state for orders placed last month? | answered | answered | yes | 0.30 | 1.00 | 1.00 | 17865 |  |
| 122 | In the first quarter of 2018, what was the average number of installments by day of the week? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16847 |  |
| 123 | How many distinct customers bought with each payment type last month? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 17145 |  |
| 124 | Which category groups had the most orders last quarter? Show the top ten. | answered | answered | yes | 1.00 | 1.00 | 1.00 | 18375 |  |
| 125 | Which ten sellers had the highest freight as a share of their revenue in the fourth quarter of 2017? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 17197 |  |
| 126 | Which three states had the highest share of 1- and 2-star reviews in 2017? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 13002 |  |
| 127 | Month by month in 2018, how many sellers sold to customers in SP? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16833 |  |
| 128 | How did the average order value of debit card orders move month by month in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 18013 |  |
| 129 | Compare 2018 revenue with 2017 for each category group. | answered | answered | NO | 0.40 | 1.00 | 0.09 | 7267 | missing columns ['current_period', 'previous_period'] |
| 130 | How did total payments in Q2 2018 compare with Q1 2018 for repeat and one-time customers? | answered | answered | NO | 0.00 | 1.00 | 1.00 | 5103 | missing columns ['current_period', 'previous_period'] |
| 131 | How much revenue came from credit card orders in the Southeast in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 19119 |  |
| 132 | How many delivered orders did customers in SP or RJ place in 2017? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 13815 |  |
| 133 | What was the average review score for orders placed in 2018, excluding São Paulo state? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16705 |  |
| 134 | Which states had more than 2,000 delivered orders in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 17668 |  |
| 135 | What is the average order value by state, counting only states with at least 1,000 delivered orders? | answered | answered | yes | 0.40 | 1.00 | 0.86 | 36897 |  |
| 136 | Show average delivery days and the late delivery rate by region for 2018. | answered | answered | yes | 1.00 | 1.00 | 1.00 | 15526 |  |
| 137 | Give me revenue and the number of orders by region for 2018. | answered | answered | yes | 1.00 | 1.00 | 1.00 | 22567 |  |
| 138 | What was revenue from March to June 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16173 |  |
| 139 | How many customers bought in the second half of 2017? | answered | answered | yes | 1.00 | 1.00 | 0.67 | 17871 |  |
| 140 | Which five cities in Rio de Janeiro state brought in the most revenue in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16241 |  |
| 141 | How much revenue in 2018 came from sellers based in Minas Gerais? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 18165 |  |
| 142 | How many repeat customers bought in each region in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 20480 |  |
| 143 | How many delivered orders placed in 2018 got a 5-star review? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 18562 |  |
| 144 | Show delivered orders per month from October 2017 to March 2018. | answered | answered | yes | 1.00 | 1.00 | 1.00 | 15633 |  |
| 145 | Which category groups had a freight ratio above 25% in 2018? | answered | answered | yes | 1.00 | 1.00 | 1.00 | 16230 |  |
| 146 | How is shipping in the Northeast? | clarify | clarify |  |  |  |  | 4313 |  |
| 147 | What does customer satisfaction look like for credit card orders? | clarify | clarify |  |  |  |  | 4169 |  |
| 148 | Who is the president of Brazil? | refused | refused |  |  |  |  | 1288 |  |
| 149 | Good morning! | greeting | greeting |  |  |  |  | 1030 |  |
| 150 | How do you define a repeat customer? | meta | meta |  |  |  |  | 1316 |  |
