# Evaluation report

- LLM: `fake` - dialect: `sqlite` - vector backend: `memory` - as-of: 2018-08-31
- Question set: `eval/holdout.jsonl` - questions: 50 (45 with gold SQL)
- **Execution accuracy: 48.9%** - status accuracy: 88.0% - needed a repair loop: 2

## By tag

| tag | n | execution accuracy |
|---|---|---|
| beyond | 15 | 20% |
| bottom | 1 | 100% |
| breakdown | 16 | 56% |
| combo | 15 | 100% |
| compare | 4 | 50% |
| filter | 14 | 36% |
| kpi | 13 | 38% |
| percent | 2 | 50% |
| phrasing | 15 | 27% |
| range | 3 | 0% |
| relative | 12 | 83% |
| seller | 1 | 0% |
| threshold | 3 | 0% |
| topn | 7 | 57% |
| trend | 5 | 40% |
| two-metrics | 2 | 50% |

## Questions

| # | question | expected | got | exec | ms | detail |
|---|---|---|---|---|---|---|
| 101 | freight ratio last month | answered | answered | yes | 106 |  |
| 102 | active sellers last month | answered | answered | yes | 174 |  |
| 103 | low review rate last year | answered | answered | yes | 70 |  |
| 104 | freight revenue by region 2018 Q1 | answered | answered | yes | 82 |  |
| 105 | orders by category group 2017 Q4 | answered | answered | yes | 330 |  |
| 106 | average order value by weekday this year | answered | answered | yes | 69 |  |
| 107 | payment value by state last month | answered | answered | yes | 64 |  |
| 108 | average review score by state March 2018 | answered | answered | yes | 130 |  |
| 109 | top 3 products by revenue last month | answered | answered | yes | 73 |  |
| 110 | bottom 5 category groups by orders placed | answered | answered | yes | 172 |  |
| 111 | top 10 states by average installments | answered | answered | yes | 161 |  |
| 112 | average delivery days by quarter 2018 in the Center-West | answered | answered | yes | 135 |  |
| 113 | cancellation rate by quarter for repeat customers | answered | answered | yes | 177 |  |
| 114 | items sold by customer type 2018 Q2 year over year | answered | answered | yes | 138 |  |
| 115 | repeat customer rate by payment type 2018 Q2 quarter over quarter | answered | answered | yes | 171 |  |
| 116 | How many orders did repeat customers place in 2017, counting every status? | answered | answered | NO | 180 | row count 7 vs gold 1 |
| 117 | Of the orders repeat customers placed last month, what percentage was delivered late? | answered | answered | yes | 90 |  |
| 118 | On average, how many items are in an order from customers in Mato Grosso? | answered | answered | NO | 206 | missing columns ['basket_size'] |
| 119 | For orders placed last month, what share of customers were repeat buyers on each day of the week? | answered | clarify | NO | 20 | status clarify: Which metric should I use? |
| 120 | How much freight did we charge last month for each payment method? | answered | answered | yes | 97 |  |
| 121 | How long did deliveries take on average in each state for orders placed last month? | answered | answered | NO | 72 | missing columns ['avg_delivery_days'] |
| 122 | In the first quarter of 2018, what was the average number of installments by day of the week? | answered | answered | NO | 108 | row count 24 vs gold 7 |
| 123 | How many distinct customers bought with each payment type last month? | answered | answered | yes | 77 |  |
| 124 | Which category groups had the most orders last quarter? Show the top ten. | answered | answered | yes | 333 |  |
| 125 | Which ten sellers had the highest freight as a share of their revenue in the fourth quarter of 2017? | answered | answered | NO | 118 | missing columns ['freight_ratio'] |
| 126 | Which three states had the highest share of 1- and 2-star reviews in 2017? | answered | answered | NO | 99 | missing columns ['low_review_rate'] |
| 127 | Month by month in 2018, how many sellers sold to customers in SP? | answered | answered | NO | 272 | missing columns ['sellers'] |
| 128 | How did the average order value of debit card orders move month by month in 2018? | answered | answered | NO | 121 | row mismatch ('2018-01', 130.8) vs ('2018-01', 88.77) |
| 129 | Compare 2018 revenue with 2017 for each category group. | answered | answered | NO | 122 | missing columns ['current_period', 'previous_period'] |
| 130 | How did total payments in Q2 2018 compare with Q1 2018 for repeat and one-time customers? | answered | answered | NO | 80 | missing columns ['current_period', 'previous_period'] |
| 131 | How much revenue came from credit card orders in the Southeast in 2018? | answered | error | NO | 76 | status error: I could not get a valid query after 3 attempt( |
| 132 | How many delivered orders did customers in SP or RJ place in 2017? | answered | answered | NO | 40 | row count 0 vs gold 1 |
| 133 | What was the average review score for orders placed in 2018, excluding São Paulo state? | answered | answered | NO | 146 | row count 27 vs gold 1 |
| 134 | Which states had more than 2,000 delivered orders in 2018? | answered | answered | NO | 174 | row count 27 vs gold 5 |
| 135 | What is the average order value by state, counting only states with at least 1,000 delivered orders? | answered | answered | NO | 225 | row count 10 vs gold 12 |
| 136 | Show average delivery days and the late delivery rate by region for 2018. | answered | answered | yes | 121 |  |
| 137 | Give me revenue and the number of orders by region for 2018. | answered | error | NO | 23 | status error: I could not get a valid query after 3 attempt( |
| 138 | What was revenue from March to June 2018? | answered | answered | NO | 62 | row mismatch (856077.86,) vs (3760512.89,) |
| 139 | How many customers bought in the second half of 2017? | answered | answered | NO | 194 | row mismatch (42136,) vs (28760,) |
| 140 | Which five cities in Rio de Janeiro state brought in the most revenue in 2018? | answered | answered | NO | 166 | row count 10 vs gold 5 |
| 141 | How much revenue in 2018 came from sellers based in Minas Gerais? | answered | answered | NO | 130 | row count 100 vs gold 1 |
| 142 | How many repeat customers bought in each region in 2018? | answered | answered | yes | 187 |  |
| 143 | How many delivered orders placed in 2018 got a 5-star review? | answered | answered | yes | 133 |  |
| 144 | Show delivered orders per month from October 2017 to March 2018. | answered | answered | NO | 66 | row count 1 vs gold 6 |
| 145 | Which category groups had a freight ratio above 25% in 2018? | answered | answered | NO | 124 | row count 10 vs gold 1 |
| 146 | How is shipping in the Northeast? | clarify | clarify |  | 12 |  |
| 147 | What does customer satisfaction look like for credit card orders? | clarify | clarify |  | 24 |  |
| 148 | Who is the president of Brazil? | refused | clarify |  | 43 |  |
| 149 | Good morning! | greeting | clarify |  | 43 |  |
| 150 | How do you define a repeat customer? | meta | clarify |  | 24 |  |
