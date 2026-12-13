"""Build factual answers from executed rows, independent of model prose.

Use actual metric units, preserve nulls, distinguish extrema from rankings, and keep
large result sets concise. The UI already exposes the complete returned table.
"""

from __future__ import annotations

import math
from typing import Any

from ..llm import ChartSpec
from ..semantic import Plan, SemanticLayer

DETAIL_LIMIT = 10


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _format(value: Any, fmt: str, currency: str) -> str:
    if value is None:
        return "not available"
    number = _number(value)
    if number is None:
        return str(value)
    if fmt == "currency":
        return f"{currency} {number:,.2f}"
    if fmt == "percent":
        return f"{number:,.2f}%"
    if fmt == "integer" or isinstance(value, int):
        return f"{number:,.0f}"
    return f"{number:,.2f}"


def grounded_result(semantic: SemanticLayer, plan: Plan, columns: list[str], rows: list[list[Any]]) -> dict:
    """The numbers and entity names in this summary are always taken from the returned result."""
    currency = str(semantic.spec.get("currency", "BRL"))
    labels = {c: c.replace("_", " ") for c in columns}
    formats = {}
    metric = plan.metrics[0] if plan.metrics else ""
    for col in columns:
        spec = semantic.metrics.get(col)
        if spec:
            labels[col] = spec.get("label", labels[col])
            formats[col] = spec.get("format", "number")
        elif plan.compare and col in ("current_period", "previous_period", "change"):
            formats[col] = semantic.metrics.get(metric, {}).get("format", "number")
        elif col == "change_pct":
            formats[col] = "percent"
    dims = [d for d in plan.dimensions if d in columns]
    time_dims = [d for d in dims if semantic.dimensions.get(d, {}).get("time")]
    value_cols = [c for c in columns if c not in dims]
    y = [c for c in value_cols if c in formats]
    chart_y = [c for c in ("current_period", "previous_period") if c in y] if plan.compare else y
    chart = ChartSpec(type="table")
    if chart_y and len(dims) == 1:
        chart = ChartSpec(type="line" if time_dims and not plan.top_n else "bar", x=dims[0], y=chart_y)
    elif chart_y and not dims and len(rows) == 1:
        chart = ChartSpec(type="kpi", y=chart_y)

    def fmt(col, row):
        return _format(row[columns.index(col)], formats.get(col, "number"), currency)

    def entity(row):
        return " / ".join(
            str(row[columns.index(d)]) if row[columns.index(d)] is not None else "not available" for d in dims
        )

    def detail(row):
        values = "; ".join(f"{labels[c]}: {fmt(c, row)}" for c in value_cols)
        return f"{entity(row)} — {values}" if dims else values

    if not rows or not columns:
        return {"summary": "No rows matched the requested filters.", "insights": [], "chart": chart}
    if len(rows) == 1:
        return {"summary": detail(rows[0]) + ".", "insights": [], "chart": chart}
    summary = f"The query returned {len(rows):,} {'groups' if dims else 'rows'}."
    insights = []
    # Do not sum averages, ratios, distinct customers, or other non-additive metrics.
    if len(dims) == 1 and len(y) == 1:
        col = y[0]
        idx = columns.index(col)
        valid = [r for r in rows if _number(r[idx]) is not None]
        if valid:
            low = min(valid, key=lambda r: r[idx])
            high = max(valid, key=lambda r: r[idx])
            if low[idx] != high[idx]:
                summary += (
                    f" Highest {labels[col]}: {entity(high)} ({fmt(col, high)});"
                    f" lowest: {entity(low)} ({fmt(col, low)})."
                )
            else:
                summary += f" The available {labels[col]} values are all {fmt(col, high)}."
    if len(rows) <= DETAIL_LIMIT:
        insights = [detail(r) for r in rows]
    elif len(time_dims) == 1 and len(dims) == 1 and not plan.top_n:
        # Result rows stay in their original SQL order; endpoints use period ordering, not metric ranking.
        ordered = sorted(rows, key=lambda r: str(r[columns.index(time_dims[0])]))
        insights = [f"First period: {detail(ordered[0])}", f"Last period: {detail(ordered[-1])}"]
    else:
        insights = [detail(r) for r in rows[:5]]
    if len(rows) > DETAIL_LIMIT:
        insights.append("The full returned result is available in the results table.")
    return {"summary": summary, "insights": insights, "chart": chart}
