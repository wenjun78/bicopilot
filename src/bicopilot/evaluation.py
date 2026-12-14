"""Evaluation of the copilot: execution accuracy plus judged answer quality.

`eval/run.py` checks the SQL: do the generated and the gold result sets match? That says nothing about the
sentence the user reads. This module adds that half. For every answered question it builds a test case from
what the copilot returned (the answer, the rows behind it, the rows of the gold SQL) and has a judge model score
it with DeepEval:

- answer correctness (G-Eval): do the figures and the ranking in the answer agree with the gold result?
- faithfulness: is every claim in the answer supported by the rows the copilot itself returned?
- answer relevancy: does the answer address the question that was asked?

The copilot and the scorer are passed in, so the tests run the whole flow on the deterministic path with a stub
scorer, and the DeepEval adapter is exercised with a stand-in judge. A real run needs a model key:
`python eval/llm_eval.py` (see the README). DeepEval is imported only when a judge is asked for.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from . import perf
from .db import run_query
from .disclosure import describe

CORRECTNESS, FAITHFULNESS, RELEVANCY = "correctness", "faithfulness", "relevancy"
METRICS = (CORRECTNESS, FAITHFULNESS, RELEVANCY)
LABELS = {CORRECTNESS: "Answer correctness", FAITHFULNESS: "Faithfulness", RELEVANCY: "Answer relevancy"}

CORRECTNESS_CRITERIA = (
    "Compare the actual output with the reference result table in the expected output, which hand-written SQL "
    "produced. Every figure, entity and ranking the actual output states must agree with the reference. Rounding, "
    "thousands separators, units, currency formatting and wording are not errors. Deduct heavily for a figure "
    "that contradicts the reference, for naming the wrong leading or trailing entity, and for giving no figure "
    "when the reference has one. Do not deduct for figures the reference does not contain unless they contradict it."
)


# ----- result-set comparison (shared with eval/run.py) --------------------------------------------
def normalise(columns: list[str], rows: list[list], ordered: bool) -> tuple[list[str], list[tuple]]:
    cols = [c.lower() for c in columns]
    out = []
    for r in rows:
        out.append(tuple(round(v, 2) if isinstance(v, float) else v for v in r))
    if not ordered:
        out.sort(key=lambda t: tuple("" if v is None else str(v) for v in t))
    return cols, out


def compare(gen_cols, gen_rows, gold_cols, gold_rows, ordered: bool) -> tuple[bool, str]:
    gc, gr = normalise(gen_cols, gen_rows, ordered)
    kc, kr = normalise(gold_cols, gold_rows, ordered)
    # the gold names the columns the question asks for; extra generated columns (e.g. change_pct) are fine
    if not set(kc) <= set(gc):
        return False, f"missing columns {sorted(set(kc) - set(gc))}"
    idx = [gc.index(c) for c in kc]
    gr_proj = [tuple(r[i] for i in idx) for r in gr]
    if not ordered:
        gr_proj.sort(key=lambda t: tuple("" if v is None else str(v) for v in t))
    if len(gr_proj) != len(kr):
        return False, f"row count {len(gr_proj)} vs gold {len(kr)}"
    for a, b in zip(gr_proj, kr):
        if a != b:
            return False, f"row mismatch {a} vs {b}"
    return True, ""


def is_ordered(gold_sql: str) -> bool:
    """Row order is part of the answer only for a top-N: ORDER BY with LIMIT (fiscal periods sort themselves)."""
    upper = gold_sql.upper()
    return " LIMIT " in upper and "ORDER BY" in upper and "fiscal_period" not in gold_sql


# ----- cases ---------------------------------------------------------------------------------------
@dataclass
class Score:
    score: float | None  # 0-1; None when the judge failed on this case
    passed: bool | None
    reason: str = ""


@dataclass
class Case:
    """One evaluation question, what the copilot did with it, and how it scored."""

    id: int
    question: str
    tags: list[str]
    expected_status: str
    status: str
    status_ok: bool
    exec_ok: bool | None  # None when the question has no gold SQL
    detail: str
    answer: str
    sql: str | None
    result_table: str  # the rows the copilot returned, as the analyst agent saw them
    gold_table: str  # the rows of the gold SQL; "" when the question has none
    method: str
    attempts: int
    critic: str | None
    total_ms: int
    llm: str
    usage: dict[str, Any]
    trace: list[dict[str, Any]] = field(default_factory=list, repr=False)
    scores: dict[str, Score] = field(default_factory=dict)


def table_text(columns: Sequence[str], rows: Sequence[Sequence[Any]], limit: int = 30) -> str:
    """A result set as plain text for the judge: header, up to `limit` rows, and a note on what was cut."""
    if not columns:
        return ""

    def cell(v: Any) -> str:
        if isinstance(v, float):
            return f"{v:.2f}"
        return "" if v is None else str(v)

    lines = [" | ".join(columns)]
    lines += [" | ".join(cell(v) for v in row) for row in rows[:limit]]
    if len(rows) > limit:
        lines.append(f"({len(rows) - limit} more rows not shown)")
    return "\n".join(lines)


def run_case(copilot, item: Mapping[str, Any], *, session_id: str = "") -> Case:
    """Ask one evaluation question and compare the result with the gold SQL."""
    settings = copilot.settings
    r = copilot.ask(item["question"], session_id=session_id)
    exec_ok, detail, gold_table = None, "", ""
    if item.get("gold_sql"):
        gold = run_query(copilot.engine, item["gold_sql"], settings.max_rows, settings.query_timeout_s)
        gold_table = table_text(gold.columns, gold.rows)
        if r["status"] == "answered":
            exec_ok, detail = compare(r["columns"], r["rows"], gold.columns, gold.rows, is_ordered(item["gold_sql"]))
        else:
            exec_ok, detail = False, f"status {r['status']}: {r['answer'][:80]}"
    return Case(
        id=item["id"],
        question=item["question"],
        tags=list(item.get("tags", [])),
        expected_status=item["expected_status"],
        status=r["status"],
        status_ok=r["status"] == item["expected_status"],
        exec_ok=exec_ok,
        detail=detail,
        answer=r["answer"],
        sql=r["sql"],
        result_table=table_text(r["columns"], r["rows"]),
        gold_table=gold_table,
        method=((r.get("method") or {}).get("sentence") or ""),
        attempts=len(r["attempts"]),
        critic=(r.get("critic") or {}).get("verdict"),
        total_ms=r["total_ms"],
        llm=r["llm"],
        usage=dict(r.get("usage") or {}),
        trace=list(r.get("trace") or []),
    )


# ----- scoring --------------------------------------------------------------------------------------
def _quiet_deepeval() -> None:
    """DeepEval reports usage to its vendor unless told not to. Off here unless the environment says otherwise."""
    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")


class Scorer:
    """Scores the answer of one case. The default scores nothing (execution accuracy and latency only)."""

    name = "none"
    metrics: tuple[str, ...] = ()
    threshold = 0.0

    def score(self, case: Case) -> dict[str, Score]:
        return {}


def scoreable(case: Case, metric: str) -> bool:
    """Only an answer can be judged, and correctness needs gold rows to judge it against."""
    if case.status != "answered" or not case.answer:
        return False
    return bool(case.gold_table) if metric == CORRECTNESS else True


class DeepEvalScorer(Scorer):
    """DeepEval metrics scored by `judge`: a DeepEval model, or the name of one DeepEval knows."""

    name = "deepeval"

    def __init__(self, judge: Any, metrics: Sequence[str] = METRICS, threshold: float = 0.7):
        unknown = sorted(set(metrics) - set(METRICS))
        if unknown:
            raise ValueError(f"unknown metrics {unknown}; choose from {list(METRICS)}")
        self.judge = judge
        self.metrics = tuple(m for m in METRICS if m in metrics)
        self.threshold = threshold

    def _metric(self, name: str):
        _quiet_deepeval()
        from deepeval.metrics import AnswerRelevancyMetric, FaithfulnessMetric, GEval

        try:
            from deepeval.test_case import SingleTurnParams as Params
        except ImportError:  # DeepEval before the rename
            from deepeval.test_case import LLMTestCaseParams as Params

        common = {"model": self.judge, "threshold": self.threshold, "async_mode": False}
        if name == CORRECTNESS:
            return GEval(
                name=LABELS[CORRECTNESS],
                criteria=CORRECTNESS_CRITERIA,
                evaluation_params=[Params.INPUT, Params.ACTUAL_OUTPUT, Params.EXPECTED_OUTPUT],
                **common,
            )
        if name == FAITHFULNESS:
            return FaithfulnessMetric(**common)
        return AnswerRelevancyMetric(**common)

    def score(self, case: Case) -> dict[str, Score]:
        _quiet_deepeval()
        from deepeval.test_case import LLMTestCase

        wanted = [m for m in self.metrics if scoreable(case, m)]
        if not wanted:
            return {}
        context = [f"Result of the query the copilot ran:\n{case.result_table}"]
        if case.method:
            context.append(f"How the figure was calculated: {case.method}")
        test_case = LLMTestCase(
            input=case.question,
            actual_output=case.answer,
            expected_output=f"Reference result:\n{case.gold_table}" if case.gold_table else None,
            retrieval_context=context,
        )
        out: dict[str, Score] = {}
        for name in wanted:
            try:
                metric = self._metric(name)
                metric.measure(test_case)
                value = None if metric.score is None else float(metric.score)
                out[name] = Score(
                    value, None if value is None else value >= self.threshold, str(metric.reason or "")[:500]
                )
            except Exception as exc:  # one failed judge call must not lose the rest of the run
                out[name] = Score(None, None, f"judge error: {describe(exc)}")  # reports are published
        return out


def make_judge(settings, model: str = ""):
    """A DeepEval judge on the copilot's own endpoint and key (any OpenAI-compatible one, Azure included).
    It is built from the agents' settings, so LLM_REASONING_EFFORT and LLM_TEMPERATURE apply to it too: a judge
    model that rejects one of them fails on every call."""
    _quiet_deepeval()
    from deepeval.models import DeepEvalBaseLLM
    from langchain_openai import ChatOpenAI

    from .llm import chat_client_kwargs

    name = model or settings.eval_judge_model or settings.llm_model

    class Judge(DeepEvalBaseLLM):
        def __init__(self, client: Any):
            self.client = client
            super().__init__(name)  # the base class calls load_model()

        def load_model(self):
            return self.client

        def get_model_name(self) -> str:
            return name

        # Structured output first. An endpoint or a schema that cannot do it, or a reply that did not parse,
        # falls back to plain text, which DeepEval parses as JSON itself.
        def generate(self, prompt: str, schema: Any = None):
            if schema is not None:
                try:
                    out = self.client.with_structured_output(schema).invoke(prompt)
                    if isinstance(out, schema):
                        return out
                except Exception:
                    pass
            return str(self.client.invoke(prompt).content)

        async def a_generate(self, prompt: str, schema: Any = None):
            if schema is not None:
                try:
                    out = await self.client.with_structured_output(schema).ainvoke(prompt)
                    if isinstance(out, schema):
                        return out
                except Exception:
                    pass
            return str((await self.client.ainvoke(prompt)).content)

    return Judge(ChatOpenAI(**chat_client_kwargs(settings, name)))


def run(
    copilot,
    items: Iterable[Mapping[str, Any]],
    scorer: Scorer | None = None,
    *,
    session_id: str = "",
    on_case: Callable[[Case], None] | None = None,
) -> list[Case]:
    """Ask every question with a cold cache, score the answers, return the cases in order."""
    scorer = scorer or Scorer()
    cases = []
    for item in items:
        copilot.cache.clear()  # latency and tokens must be those of a real answer
        case = run_case(copilot, item, session_id=session_id)
        case.scores = scorer.score(case)
        cases.append(case)
        if on_case:
            on_case(case)
    return cases


# ----- summary and report ---------------------------------------------------------------------------
def summarise(cases: Sequence[Case], scorer: Scorer | None = None) -> dict[str, Any]:
    scorer = scorer or Scorer()
    with_gold = [c for c in cases if c.exec_ok is not None]
    by_tag: dict[str, list[bool]] = {}
    for c in with_gold:
        for tag in c.tags:
            by_tag.setdefault(tag, []).append(bool(c.exec_ok))
    metrics = {}
    for name in scorer.metrics:
        scored = [c.scores[name] for c in cases if name in c.scores]
        values = [s.score for s in scored if s.score is not None]
        metrics[name] = {
            "label": LABELS[name],
            "scored": len(values),
            "judge_errors": len(scored) - len(values),
            "mean": sum(values) / len(values) if values else None,
            "pass_rate": sum(1 for v in values if v >= scorer.threshold) / len(values) if values else None,
        }
    return {
        "questions": len(cases),
        "with_gold": len(with_gold),
        "execution_accuracy": sum(1 for c in with_gold if c.exec_ok) / len(with_gold) if with_gold else None,
        "status_accuracy": sum(1 for c in cases if c.status_ok) / len(cases) if cases else None,
        "repaired": sum(1 for c in cases if c.attempts > 1),
        "by_tag": {tag: {"n": len(v), "accuracy": sum(v) / len(v)} for tag, v in sorted(by_tag.items())},
        "threshold": scorer.threshold,
        "metrics": metrics,
        # evaluation questions are asked with a cold cache, so none of them is a cache hit
        "performance": perf.summarise([{**asdict(c), "cached": False} for c in cases]),
    }


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}"


def _score(score: Score | None) -> str:
    if score is None:
        return ""
    return "error" if score.score is None else f"{score.score:.2f}"


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def _tracing_lines(tracing: Mapping[str, Any]) -> list[str]:
    """The Tracing section: what Langfuse returned for the run's session, beside the run's own count."""
    local = tracing["server"].split(":")[0] in ("localhost", "127.0.0.1")
    where = f"`{tracing['server']}`" + (" (self-hosted, started beside this evaluation)" if local else "")
    version = f" {tracing['version']}" if tracing.get("version") else ""
    lines = [f"- Langfuse{version} at {where}, session `{tracing['session']}`, environment `{tracing['environment']}`"]
    own = tracing["own"]
    held = tracing.get("langfuse")
    if held is None:
        return lines + [f"- The traces could not be read back: {tracing.get('error', 'no reason given')}"]
    lines.append(
        f"- Read back through its API: {held['traces']:,} traces, {held['observations']:,} observations, "
        f"{held['model_calls']:,} model calls, {held['input_tokens']:,} tokens in, {held['output_tokens']:,} tokens out"
    )
    lines.append(
        f"- This run's own count: {own['questions']:,} questions, {own['model_calls']:,} model calls, "
        f"{own['input_tokens']:,} tokens in, {own['output_tokens']:,} tokens out"
    )
    same = all(held[key] == own[key] for key in ("model_calls", "input_tokens", "output_tokens"))
    lines.append(
        "- The two counts of model calls and tokens agree."
        if same
        else "- The two counts differ; the figures in the rest of this report are the run's own."
    )
    if held.get("cost_usd") is not None:
        lines.append(
            f"- Cost as Langfuse priced those calls: ${held['cost_usd']:,.4f} "
            "(the cost per question above uses the prices stated at the top, applied to every token)"
        )
    return lines


def render_report(cases: Sequence[Case], summary: Mapping[str, Any], meta: Mapping[str, str]) -> str:
    """Markdown report. `meta` is shown as written: model, judge, date and so on."""
    lines = ["# LLM evaluation report", ""]
    lines += [f"- {key}: {value}" for key, value in meta.items()]
    lines += [
        f"- Questions: {summary['questions']} ({summary['with_gold']} with gold SQL)",
        f"- **Execution accuracy: {_pct(summary['execution_accuracy'])}** - status accuracy: "
        f"{_pct(summary['status_accuracy'])} - needed a repair loop: {summary['repaired']}",
    ]
    if summary["metrics"]:
        lines += [
            "",
            f"## Answer quality (judged, pass at {summary['threshold']:.2f})",
            "",
            "| metric | answers scored | mean score | pass rate | judge errors |",
            "|---|---|---|---|---|",
        ]
        for m in summary["metrics"].values():
            mean = "-" if m["mean"] is None else f"{m['mean']:.2f}"
            lines.append(f"| {m['label']} | {m['scored']} | {mean} | {_pct(m['pass_rate'])} | {m['judge_errors']} |")
    lines += ["", "## Latency, tokens and cost", ""] + perf.markdown_lines(summary["performance"])
    if summary.get("tracing"):
        lines += ["", "## Tracing", ""] + _tracing_lines(summary["tracing"])
    lines += ["", "## Execution accuracy by tag", "", "| tag | n | execution accuracy |", "|---|---|---|"]
    lines += [f"| {tag} | {v['n']} | {v['accuracy']:.0%} |" for tag, v in summary["by_tag"].items()]
    names = list(summary["metrics"])
    header = ["#", "question", "expected", "got", "exec"] + [LABELS[n].lower() for n in names] + ["ms", "detail"]
    lines += ["", "## Questions", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for c in cases:
        ex = "" if c.exec_ok is None else ("yes" if c.exec_ok else "NO")
        row = [str(c.id), _cell(c.question), c.expected_status, c.status, ex]
        row += [_score(c.scores.get(n)) for n in names] + [str(c.total_ms), _cell(c.detail[:60])]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def to_json(cases: Sequence[Case], summary: Mapping[str, Any], meta: Mapping[str, str]) -> dict[str, Any]:
    """The same content for tooling. The per-step trace is left out; the run log keeps it."""
    return {
        "meta": dict(meta),
        "summary": dict(summary),
        "cases": [{k: v for k, v in asdict(c).items() if k != "trace"} for c in cases],
    }
