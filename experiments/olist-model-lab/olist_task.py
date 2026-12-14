"""Task-specific model lab: BI Copilot's real Olist data and governed metric contract."""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

from bicopilot.config import Settings
from bicopilot.db import ensure_warehouse, make_engine, run_query
from bicopilot.evaluation import compare, is_ordered
from bicopilot.semantic import Filter, Plan, SemanticLayer, TimeFilter
from bicopilot.sqlguard import guard

ROOT = Path(__file__).resolve().parents[2]
MODEL = "Qwen/Qwen2.5-Coder-0.5B-Instruct"
REVISION = "ea3f2471cf1b1f0db85067f1ef93848e38e88c25"
# Fixed before training, spanning KPI, filter, breakdown, rank, pivot and chronological trends.
TEST_IDS = {1, 3, 4, 6, 8, 12, 17, 27, 30, 38, 42, 43}


def warehouse():
    settings = Settings(_env_file=None)
    engine = make_engine(settings)
    ensure_warehouse(engine)
    semantic = SemanticLayer.load(ROOT / "semantic")
    count = run_query(engine, "SELECT COUNT(*) AS n FROM fact_orders", 1, 20).rows[0][0]
    assert count == 99441, count
    return settings, engine, semantic


def benchmark():
    return [json.loads(line) for line in (ROOT / "eval/questions.jsonl").read_text().splitlines() if line.strip()]


def compact_plan(plan):
    return json.dumps(
        plan.model_dump(
            exclude={"steps", "clarification", "options", "unsupported_reason"},
            exclude_none=True,
            exclude_defaults=True,
        ),
        separators=(",", ":"),
    )


def messages(sem, item):
    plan = Plan.model_validate(item["plan"])
    dims = set(plan.dimensions) | {f.dimension for f in plan.filters}
    if plan.time:
        # The date join and columns are specified below even for scalar questions.
        pass
    system = (
        "You generate one read-only PostgreSQL SELECT for BI Copilot's real Olist warehouse. "
        "Return SQL only, no prose or markdown. Output aliases must be the governed metric/dimension IDs. "
        "Use these tables and exact join keys. fact_orders o(order_id, customer_key, purchase_date, status, "
        "product_value, freight_value, payment_value, payment_type, installments, review_score, delivered_late, "
        "delivery_days, item_count); fact_order_items oi(order_id, customer_key, seller_key, product_key, "
        "purchase_date, status, price, freight_value); dim_customer c(customer_key, customer_state, region, "
        "customer_city, is_repeat); dim_product p(product_key, category, category_group); "
        "dim_seller s(seller_key, seller_state, seller_region, seller_city); "
        "dim_date d(date_key, year, quarter, year_month, year_quarter). "
        "Join d on purchase_date=date_key; c on customer_key; p on oi.product_key; s on oi.seller_key; "
        "o and oi on order_id. Use order-item grain when slicing order attributes by product or seller; "
        "do not deduplicate unless the metric explicitly uses DISTINCT. "
        "Use exact metric formulas and required filters, explicit GROUP BY, ascending calendar order for "
        "time series, metric DESC for rankings unless bottom requested. All money is BRL. "
        "As of 2018-08-31; apply the resolved period only. Use LIMIT for ranked/grouped results. "
    )
    cards = [sem.metric_card(m) for m in plan.metrics]
    cards += [sem.dimension_card(d) for d in sorted(dims) if d in sem.dimensions]
    user = item["question"] + "\nGoverned definitions:\n" + "\n".join(cards)
    user += "\nResolved plan (not SQL): " + compact_plan(plan)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def signature(sql):
    # Normalise syntax/whitespace via the same guard; exclude exact normalized gold queries.
    return guard(sql, "postgresql").sql.lower()


def datasets(settings, engine, sem):
    gold = [x for x in benchmark() if x.get("gold_sql")]
    gold_signatures = {signature(x["gold_sql"]) for x in gold}
    holdout = []
    for item in gold:
        if item["id"] in TEST_IDS:
            plan = sem.plan_from_resolution(sem.resolve(item["question"], date(2018, 8, 31)))
            assert plan.metrics and not plan.needs_clarification, item["question"]
            holdout.append({**item, "plan": plan.model_dump()})
    assert len(holdout) == len(TEST_IDS)
    # New question/SQL supervision generated from the actual semantic contract, not fabricated records.
    # Explicit state/quarter scopes differ from the published benchmark. Data is never used to fabricate labels.
    candidates = []
    for metric in sem.metrics:
        label = sem.metrics[metric]["label"]
        for state, year, quarter in [("RJ", 2017, 2), ("MG", 2018, 1), ("PR", 2017, 4)]:
            plan = Plan(
                metrics=[metric],
                filters=[Filter(dimension="state", value=state)],
                time=TimeFilter(fiscal_year=year, fiscal_quarter=quarter),
            )
            sql, notes = sem.compile_sql(plan)
            if notes or signature(sql) in gold_signatures:
                continue
            candidates.append(
                {
                    "question": f"{label} in customer state {state} in Q{quarter} {year}",
                    "gold_sql": sql,
                    "plan": plan.model_dump(),
                }
            )
        for dim, year, quarter in [("region", 2017, 3), ("month", 2018, 2)]:
            plan = Plan(metrics=[metric], dimensions=[dim], time=TimeFilter(fiscal_year=year, fiscal_quarter=quarter))
            sql, notes = sem.compile_sql(plan)
            if notes or signature(sql) in gold_signatures:
                continue
            candidates.append(
                {"question": f"{label} by {dim} in Q{quarter} {year}", "gold_sql": sql, "plan": plan.model_dump()}
            )
    random.Random(42).shuffle(candidates)
    train, seen = [], set()
    for item in candidates:
        key = signature(item["gold_sql"])
        if key in seen:
            continue
        result = run_query(
            engine, guard(item["gold_sql"], engine.dialect.name).sql, settings.max_rows, settings.query_timeout_s
        )
        if not result.rows or all(v is None for row in result.rows for v in row):
            continue
        train.append(item)
        seen.add(key)
        if len(train) == 48:
            break
    assert len(train) == 48 and not seen.intersection(gold_signatures)
    assert not {x["question"].casefold() for x in train}.intersection(x["question"].casefold() for x in gold)
    return train, holdout


def score(settings, engine, item, generated):
    try:
        actual = run_query(
            engine, guard(generated, engine.dialect.name).sql, settings.max_rows, settings.query_timeout_s
        )
    except Exception as exc:
        return {
            "id": item["id"],
            "exec_ok": False,
            "valid_sql": False,
            "detail": str(exc)[:300],
            "generated": generated,
        }
    expected = run_query(engine, item["gold_sql"], settings.max_rows, settings.query_timeout_s)
    ok, detail = compare(actual.columns, actual.rows, expected.columns, expected.rows, is_ordered(item["gold_sql"]))
    return {"id": item["id"], "exec_ok": ok, "valid_sql": True, "detail": detail, "generated": generated}


def summary(cases):
    return {
        "questions": len(cases),
        "valid_sql": sum(x["valid_sql"] for x in cases),
        "correct_results": sum(x["exec_ok"] for x in cases),
        "execution_accuracy": sum(x["exec_ok"] for x in cases) / len(cases),
        "cases": cases,
    }
