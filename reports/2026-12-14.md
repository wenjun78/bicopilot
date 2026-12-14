# Sales briefing - 2026-12-14

Compiled by reporting-agent from `bi-copilot` v0.1.0 over A2A.

## revenue by region this fiscal year

_completed_ - The query returned 5 groups. Highest Revenue (GMV): Southeast (BRL 4,786,051.31); lowest: North (BRL 161,528.92).

- Southeast — Revenue (GMV): BRL 4,786,051.31
- South — Revenue (GMV): BRL 1,033,908.97
- Northeast — Revenue (GMV): BRL 785,374.79
- Center-West — Revenue (GMV): BRL 451,261.13
- North — Revenue (GMV): BRL 161,528.92

Note: "this year" resolved to 2018 (calendar periods, as of 2018-08-31).

| region | revenue |
|---|---|
| Southeast | 4,786,051.31 |
| South | 1,033,908.97 |
| Northeast | 785,374.79 |
| Center-West | 451,261.13 |
| North | 161,528.92 |

<details><summary>SQL</summary>

```sql
SELECT
  c.region AS region,
  SUM(oi.price) AS revenue
FROM fact_order_items AS oi
JOIN dim_date AS d
  ON oi.purchase_date = d.date_key
JOIN dim_customer AS c
  ON oi.customer_key = c.customer_key
WHERE
  oi.status = 'delivered' AND d.year = 2018
GROUP BY
  c.region
ORDER BY
  revenue DESC NULLS FIRST
LIMIT 100
```

</details>

## revenue by region year over year FY2026

_completed_ - No rows matched the requested filters.

Note: "fy2026" resolved to 2026 (calendar periods, as of 2018-08-31).

<details><summary>SQL</summary>

```sql
SELECT
  cur.region AS region,
  cur.revenue AS current_period,
  prev.revenue AS previous_period,
  cur.revenue - prev.revenue AS change,
  (
    cur.revenue - prev.revenue
  ) * 100.0 / NULLIF(prev.revenue, 0) AS change_pct
FROM (
  SELECT
    c.region AS region,
    SUM(oi.price) AS revenue
  FROM fact_order_items AS oi
  JOIN dim_date AS d
    ON oi.purchase_date = d.date_key
  JOIN dim_customer AS c
    ON oi.customer_key = c.customer_key
  WHERE
    oi.status = 'delivered' AND d.year = 2026
  GROUP BY
    c.region
  ORDER BY
    revenue DESC NULLS FIRST
) AS cur
LEFT JOIN (
  SELECT
    c.region AS region,
    SUM(oi.price) AS revenue
  FROM fact_order_items AS oi
  JOIN dim_date AS d
    ON oi.purchase_date = d.date_key
  JOIN dim_customer AS c
    ON oi.customer_key = c.customer_key
  WHERE
    oi.status = 'delivered' AND d.year = 2025
  GROUP BY
    c.region
  ORDER BY
    revenue DESC NULLS FIRST
) AS prev
  ON cur.region = prev.region
ORDER BY
  current_period DESC NULLS FIRST
LIMIT 100
```

</details>

## gross margin % by product category this fiscal year

_input-required_ - Which metric should I use?

## top 5 customers by revenue last quarter

_completed_ - The query returned 2 groups. Highest Revenue (GMV): one-time (BRL 2,671,765.26); lowest: repeat (BRL 135,391.38).

- one-time — Revenue (GMV): BRL 2,671,765.26
- repeat — Revenue (GMV): BRL 135,391.38

Note: "last quarter" resolved to 2018 Q2 (calendar periods, as of 2018-08-31).

| customer_type | revenue |
|---|---|
| one-time | 2,671,765.26 |
| repeat | 135,391.38 |

<details><summary>SQL</summary>

```sql
SELECT
  CASE WHEN c.is_repeat = 1 THEN 'repeat' ELSE 'one-time' END AS customer_type,
  SUM(oi.price) AS revenue
FROM fact_order_items AS oi
JOIN dim_date AS d
  ON oi.purchase_date = d.date_key
JOIN dim_customer AS c
  ON oi.customer_key = c.customer_key
WHERE
  oi.status = 'delivered' AND d.year = 2018 AND d.quarter = 2
GROUP BY
  CASE WHEN c.is_repeat = 1 THEN 'repeat' ELSE 'one-time' END
ORDER BY
  revenue DESC NULLS FIRST
LIMIT 5
```

</details>

## cancellation rate by channel

_completed_ - Cancellation rate %: 0.63%.

| cancellation_rate |
|---|
| 0.63 |

<details><summary>SQL</summary>

```sql
SELECT
  SUM(CASE WHEN o.status = 'canceled' THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(*), 0) AS cancellation_rate
FROM fact_orders AS o
LIMIT 500
```

</details>

## orders this quarter vs last quarter

_completed_ - current period: 12,510; previous period: 19,646; change: -7,136; change pct: -36.32%.

Note: "this quarter vs last" resolved to 2018 Q3 (calendar periods, as of 2018-08-31).

| current_period | previous_period | change | change_pct |
|---|---|---|---|
| 12510 | 19646 | -7136 | -36.32 |

<details><summary>SQL</summary>

```sql
SELECT
  cur.order_count AS current_period,
  prev.order_count AS previous_period,
  cur.order_count - prev.order_count AS change,
  (
    cur.order_count - prev.order_count
  ) * 100.0 / NULLIF(prev.order_count, 0) AS change_pct
FROM (
  SELECT
    COUNT(DISTINCT o.order_id) AS order_count
  FROM fact_orders AS o
  JOIN dim_date AS d
    ON o.purchase_date = d.date_key
  WHERE
    o.status = 'delivered' AND d.year = 2018 AND d.quarter = 3
) AS cur, (
  SELECT
    COUNT(DISTINCT o.order_id) AS order_count
  FROM fact_orders AS o
  JOIN dim_date AS d
    ON o.purchase_date = d.date_key
  WHERE
    o.status = 'delivered' AND d.year = 2018 AND d.quarter = 2
) AS prev
LIMIT 500
```

</details>
