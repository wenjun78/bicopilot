"""Regression tests for critic rewrites and evidence-grounded answers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bicopilot.agents.graph import build_graph
from bicopilot.agents.grounded import grounded_result
from bicopilot.agents.state import Runtime
from bicopilot.evaluation import run_case
from bicopilot.llm import AnalysisOut, CriticOut, FakeLLM
from bicopilot.semantic import Plan

FAILED_IDS = {17, 30, 38, 39, 42, 43}
QUESTIONS = [
    item
    for line in (Path(__file__).resolve().parents[1] / "eval" / "questions.jsonl").read_text().splitlines()
    if line.strip()
    for item in [json.loads(line)]
    if item["id"] in FAILED_IDS
]


class MisleadingCritic(FakeLLM):
    """Simulate a model with incorrect numerical prose and an unnecessary SQL repair."""

    name = "openai"

    def structured(self, task, schema, system, user, context):
        if schema is AnalysisOut:
            return AnalysisOut(summary="Made-up revenue: 987654321.00", insights=["Invented result"])
        if schema is CriticOut:
            return CriticOut(verdict="revise", reason="Unnecessary rewrite", fix_hint="Change metric grain and order")
        return super().structured(task, schema, system, user, context)


@pytest.mark.parametrize("item", QUESTIONS, ids=[str(item["id"]) for item in QUESTIONS])
def test_governed_sql_survives_bad_critic(copilot, monkeypatch, item):
    llm = MisleadingCritic(copilot.semantic)
    runtime = Runtime(
        copilot.settings,
        copilot.semantic,
        copilot.retriever,
        llm,
        copilot.engine,
        copilot.dictionary,
        copilot.masked_columns,
    )
    monkeypatch.setattr(copilot, "llm", llm)
    monkeypatch.setattr(copilot, "graph", build_graph(runtime))
    copilot.cache.clear()
    try:
        case = run_case(copilot, item)
        assert case.exec_ok, case.detail
        assert case.attempts == 1
        assert "987654321" not in case.answer and "Invented result" not in case.answer
        assert any(e["node"] == "analyst.critic" and e["revision_blocked"] for e in case.trace)
    finally:
        copilot.cache.clear()


def test_grounded_summary_preserves_units_extrema_and_nulls(copilot):
    result = grounded_result(
        copilot.semantic,
        Plan(metrics=["late_delivery_rate"], dimensions=["region"], order="asc"),
        ["region", "late_delivery_rate"],
        [["North", 2.5], ["South", 12.75], ["West", None]],
    )
    assert "South (12.75%)" in result["summary"]
    assert "North (2.50%)" in result["summary"]
    assert any("West" in line and "not available" in line for line in result["insights"])
    assert result["chart"].type == "bar"


def test_grounded_single_value_and_empty_rows(copilot):
    plan = Plan(metrics=["revenue"])
    result = grounded_result(copilot.semantic, plan, ["revenue"], [[1234567.89]])
    assert "1,234,567.89" in result["summary"] and result["chart"].type == "kpi"
    empty = grounded_result(copilot.semantic, plan, ["revenue"], [])
    assert "No rows matched" in empty["summary"]


def test_grounded_comparison_has_correct_units(copilot):
    result = grounded_result(
        copilot.semantic,
        Plan(metrics=["revenue"], compare="yoy"),
        ["current_period", "previous_period", "change", "change_pct"],
        [[200, 100, 100, 100]],
    )
    assert "BRL 200.00" in result["summary"] and "100.00%" in result["summary"]
    assert result["chart"].y == ["current_period", "previous_period"]
