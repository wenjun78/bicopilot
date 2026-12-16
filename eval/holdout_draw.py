"""Draw the combinations behind the held-out questions, and assemble their gold SQL from the semantic layer.

The development set (eval/questions.jsonl) is what the semantic compiler was built against, so its 100 % says
little about a question nobody has asked yet. This script picks what the held-out set (eval/holdout.jsonl) asks
about, so that the choice is not the author's:

    python eval/holdout_draw.py            # the drawn combinations, with gold SQL, as JSON lines
    python eval/holdout_draw.py --check    # eval/holdout.jsonl still carries that gold SQL (CI runs this)

Two strata of 15 are drawn with a fixed seed from the governed metrics, dimensions and periods, in the
development set's mix of shapes (single figure, breakdown, top-N, trend, comparison). A draw is rejected, and
drawn again, when:
- the development set already has that metric with that dimension in that shape;
- the dimension says nothing for the metric (order status for a delivered-only metric, review score for a
  review metric, customer type for the repeat rate);
- the metric is an order-level average, sum or rate and the dimension belongs to a product or a seller: an
  order with several items would count once per item, which is a convention of the compiler rather than
  something a gold query can decide on its own.
After the draw, a combination whose gold result cannot be compared fairly is replaced (REJECTED below says
which four, and why): a top-N with a tie at the cut, and a breakdown by a column with missing values.

The wording of each question is then written by hand (eval/holdout.jsonl records which draw it belongs to).
The gold SQL printed here is assembled from the layer's own expressions, filters and joins by the few functions
below, which share no code with the application; it is reviewed by hand before it goes into the file. The third
stratum ("beyond") is not drawn: those questions and their gold SQL are written by hand.

Nothing here runs in the application or in the tests.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SEED = 20261217
SHAPES = ["kpi"] * 3 + ["breakdown"] * 5 + ["topn"] * 3 + ["trend"] * 2 + ["compare"] * 2  # the dev set's mix, on 15
STRATA = ("combo", "phrasing")

ORDER_DIMS = {"status", "payment_type", "review_score"}  # columns of fact_orders
ITEM_SIDE = {"dim_product", "dim_seller"}
BREAKDOWN_DIMS = ["region", "state", "customer_type", "category_group", "seller_region", "seller_state", "status",
                  "payment_type", "review_score", "weekday"]  # fmt: skip
TOPN_DIMS = ["state", "city", "category", "category_group", "product", "seller", "seller_state"]
FILTER_DIMS = [
    "state",
    "region",
    "customer_type",
    "category_group",
    "payment_type",
]  # the ones whose values the layer lists
PERIODS = [None, "2017", "2018", "2017-Q4", "2018-Q1", "2018-Q2", "2017-11", "2018-03",
           "last month", "last quarter", "this year", "last year"]  # fmt: skip
TRENDS = [("month", "2017"), ("month", "2018"), ("quarter", None), ("quarter", "2018"), ("year", None)]
COMPARISONS = [("2018", "2017"), ("2018-Q1", "2017-Q1"), ("2018-Q2", "2018-Q1"), ("2018-Q2", "2017-Q2")]
DELIVERED_ONLY = "status = 'delivered'"


def layer() -> dict:
    return yaml.safe_load((ROOT / "semantic" / "metrics.yaml").read_text(encoding="utf-8"))


def seen_in_development(spec: dict) -> set[tuple]:
    """What the development set already asks, read off its gold SQL: (metric, dimension, shape), and for a single
    figure the period and the filter as well, since those are all that tell two such questions apart."""
    seen = set()
    by_length = sorted(spec["metrics"].items(), key=lambda kv: -len(kv[1]["sql"]))  # a ratio contains a sum
    columns = {d["column"]: name for name, d in spec["dimensions"].items()}
    for line in (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line) if line.strip() else {}
        sql = item.get("gold_sql") or ""
        if not sql:
            continue
        metric = next((m for m, d in by_length if d["sql"] in sql), None)
        dim = next((d for d in spec["dimensions"] if re.search(rf"\bAS {d}\b", sql)), None)
        tags = item["tags"]
        shape = next((t for t in ("compare", "topn", "trend", "breakdown", "kpi") if t in tags), "kpi")
        if shape != "kpi":
            seen.add((metric, dim, shape))
            continue
        same_month = re.sub(r"d\.year_month >= ('[\d-]+') AND d\.year_month <= \1", r"d.year_month = \1", sql)
        period = tuple(sorted(re.findall(r"d\.(?:year|quarter|year_month) <?= '?[\w-]+'?", same_month)))
        flt = next(((columns[c], v) for c, v in re.findall(r"(\w\.\w+) = '([^']+)'", sql) if c in columns), None)
        seen.add((metric, period, flt))
    return seen


def allowed(spec: dict, metric: str, dim: str) -> bool:
    m, d = spec["metrics"][metric], spec["dimensions"][dim]
    filters = " ".join(m.get("filters", []))
    distinct = m["sql"].startswith("COUNT(DISTINCT") and "CASE" not in m["sql"]
    if dim == "status" and (DELIVERED_ONLY in filters or metric == "cancellation_rate"):
        return False
    if dim == "review_score" and "review_score" in m["sql"]:
        return False
    if dim == "customer_type" and metric == "repeat_customer_rate":
        return False
    if m["base"] == "fact_orders" and d["table"] in ITEM_SIDE and not distinct:
        return False
    return True


# ----- gold SQL from the layer ------------------------------------------------------------------
def period_sql(period: str | None) -> list[str]:
    """Calendar periods through dim_date, relative ones against the layer's as-of date (2018-08-31)."""
    relative = {"last month": "2018-07", "last quarter": "2018-Q2", "last year": "2017"}
    period = relative.get(period, period)
    if period is None:
        return []
    if period == "this year":  # 2018 to date: the partial tail after August is excluded by the as-of date
        return ["d.year = 2018", "d.year_month <= '2018-08'"]
    if re.fullmatch(r"\d{4}", period):
        return [f"d.year = {period}"]
    if m := re.fullmatch(r"(\d{4})-Q(\d)", period):
        return [f"d.year = {m.group(1)}", f"d.quarter = {m.group(2)}"]
    return [f"d.year_month = '{period}'"]


def select(spec: dict, metric: str, dim: str | None, period: str | None, flt: tuple[str, str] | None,
           alias: str | None = None) -> tuple[str, str, str]:  # fmt: skip
    """(select list, FROM ... WHERE ..., group-by column) for one metric over one period."""
    m = spec["metrics"][metric]
    dims = [x for x in (dim, flt[0] if flt else None) if x]
    tables = {spec["dimensions"][x]["table"] for x in dims}
    order_cols = any(x in ORDER_DIMS for x in dims)
    base = m["base"]
    if base == "fact_orders" and tables & ITEM_SIDE:
        base = "fact_order_items"  # an order-level distinct count by product or seller goes through the item lines
    b = spec["bases"][base]
    joins = []
    if period is not None or (dim and spec["dimensions"][dim].get("table") == "dim_date"):
        joins.append(b["joins"]["dim_date"])
    for table in ("dim_customer", "dim_product", "dim_seller"):
        if table in tables or table in m.get("requires", []):
            joins.append(b["joins"][table])
    if base == "fact_order_items" and (m["base"] == "fact_orders" or order_cols):
        joins.append(b["joins"]["fact_orders"])
    where = list(m.get("filters", [])) + period_sql(period)
    if flt:
        where.append(f"{spec['dimensions'][flt[0]]['column']} = '{flt[1]}'")
    col = spec["dimensions"][dim]["column"] if dim else ""
    cols = (f"{col} AS {dim}, " if dim else "") + f"{m['sql']} AS {alias or metric}"
    body = f"FROM {base} {b['alias']} {' '.join(joins)}".rstrip()
    if where:
        body += " WHERE " + " AND ".join(where)
    return cols, body, col


def gold(spec: dict, draw: dict) -> str:
    metric, dim, flt = draw["metric"], draw.get("dimension"), draw.get("filter")
    flt = tuple(flt) if flt else None
    if draw["shape"] == "compare":
        cur_cols, cur_body, col = select(spec, metric, dim, draw["period"], flt, alias="m")
        prev_cols, prev_body, _ = select(spec, metric, dim, draw["previous"], flt, alias="m")
        if not dim:
            return (f"SELECT cur.m AS current_period, prev.m AS previous_period "
                    f"FROM (SELECT {cur_cols} {cur_body}) cur, (SELECT {prev_cols} {prev_body}) prev")  # fmt: skip
        return (f"SELECT cur.{dim} AS {dim}, cur.m AS current_period, prev.m AS previous_period "
                f"FROM (SELECT {cur_cols} {cur_body} GROUP BY {col}) cur "
                f"LEFT JOIN (SELECT {prev_cols} {prev_body} GROUP BY {col}) prev ON cur.{dim} = prev.{dim}")  # fmt: skip
    cols, body, col = select(spec, metric, dim, draw.get("period"), flt)
    sql = f"SELECT {cols} {body}"
    if dim:
        sql += f" GROUP BY {col}"
    if draw["shape"] == "topn":
        sql += f" ORDER BY {metric} {'ASC' if draw['bottom'] else 'DESC'} LIMIT {draw['n']}"
    elif draw["shape"] == "trend":
        sql += f" ORDER BY {col}"
    return sql


# ----- the draw -------------------------------------------------------------------------------------
# Draws replaced after their gold SQL was run, because the result cannot be compared fairly: row order is part
# of a top-N answer, so a tie at the cut has no single right answer, and a grouping column with missing values
# has a group that an answer may or may not show. Each replacement comes from a generator of its own, so no
# other draw moves. Keyed by (metric, dimension, shape, period).
REJECTED = {
    ("repeat_customer_rate", "review_score", "breakdown", None): "orders without a review form a group of their own",
    ("freight", "review_score", "breakdown", "2018"): "orders without a review form a group of their own",
    ("freight_ratio", "product", "topn", "2017"): "two products tie for first place",
    ("low_review_rate", "city", "topn", "2018-03"): "cities tie at 100 %",
}


def propose(spec: dict, rng: random.Random, stratum: str, shape: str, metric: str) -> dict:
    d: dict = {"stratum": stratum, "shape": shape, "metric": metric}
    if shape == "kpi":
        d["period"] = rng.choice(PERIODS)
        if rng.random() < 0.5:
            dim = rng.choice(FILTER_DIMS)
            d["filter"] = [dim, rng.choice(spec["dimensions"][dim]["values"])]
    elif shape == "breakdown":
        d["dimension"], d["period"] = rng.choice(BREAKDOWN_DIMS), rng.choice(PERIODS)
    elif shape == "topn":
        d["dimension"], d["period"] = rng.choice(TOPN_DIMS), rng.choice(PERIODS)
        d["n"], d["bottom"] = rng.choice([3, 5, 10]), rng.random() < 0.25
    elif shape == "trend":
        d["dimension"], d["period"] = rng.choice(TRENDS)
        if rng.random() < 0.5:
            dim = rng.choice(FILTER_DIMS)
            d["filter"] = [dim, rng.choice(spec["dimensions"][dim]["values"])]
    else:
        d["period"], d["previous"] = rng.choice(COMPARISONS)
        if rng.random() < 0.5:
            d["dimension"] = rng.choice(["region", "category_group", "payment_type", "customer_type"])
    return d


def key_of(d: dict) -> tuple:
    if d["shape"] == "kpi":
        return (d["metric"], tuple(sorted(period_sql(d["period"]))), tuple(d["filter"]) if "filter" in d else None)
    return (d["metric"], d.get("dimension"), d["shape"])


def rejected(d: dict) -> str | None:
    return REJECTED.get((d["metric"], d.get("dimension"), d["shape"], d.get("period")))


def admissible(spec: dict, d: dict, taken: set) -> bool:
    used = [x for x in (d.get("dimension"), (d.get("filter") or [None])[0]) if x]
    return key_of(d) not in taken and all(allowed(spec, d["metric"], x) for x in used) and len(set(used)) == len(used)


def draw_all() -> list[dict]:
    spec = layer()
    rng = random.Random(SEED)
    taken = seen_in_development(spec)
    metrics = list(spec["metrics"])
    draws = []
    for stratum in STRATA:
        pool = rng.sample(metrics, len(SHAPES))  # 15 different metrics in each stratum
        for shape, metric in zip(SHAPES, pool):
            for _ in range(200):
                d = propose(spec, rng, stratum, shape, metric)
                if admissible(spec, d, taken):
                    taken.add(key_of(d))
                    break
            else:
                raise SystemExit(f"no admissible draw for {metric} as {shape}")
            draws.append(d)
    for n, first in enumerate(draws, 1):
        reason = rejected(first)
        if not reason:
            continue
        again = random.Random(f"{SEED}/{n}")
        for _ in range(200):
            d = propose(spec, again, first["stratum"], first["shape"], first["metric"])
            if admissible(spec, d, taken) and not rejected(d):
                taken.add(key_of(d))
                break
        else:
            raise SystemExit(f"no replacement for draw {n}")
        was = ", ".join(str(first[k]) for k in ("dimension", "period") if first.get(k))
        d["replaces"] = f"{was}: {reason}"
        draws[n - 1] = d
    for d in draws:
        d["gold_sql"] = gold(spec, d)
    return draws


def check() -> int:
    """The drawn questions in eval/holdout.jsonl still carry the gold SQL this script assembles: a definition
    changed in the semantic layer has to reach the held-out gold as well."""
    held = {}
    for line in (ROOT / "eval" / "holdout.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line) if line.strip() else {}
        if item.get("draw"):
            held[item["draw"]] = item["gold_sql"]
    stale = [n for n, d in enumerate(draw_all(), 1) if held.get(n) != d["gold_sql"]]
    if stale or len(held) != len(SHAPES) * len(STRATA):
        print(f"eval/holdout.jsonl no longer matches the draw: {stale or 'a drawn question is missing'}")
        return 1
    print(f"{len(held)} drawn questions carry the gold SQL assembled from the semantic layer")
    return 0


if __name__ == "__main__":
    import sys

    if "--check" in sys.argv:
        sys.exit(check())
    for n, d in enumerate(draw_all(), 1):
        print(json.dumps({"draw": n, **d}, ensure_ascii=False))
