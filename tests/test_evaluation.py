"""Evaluation harness: result comparison, the run loop, the report, and the DeepEval adapter.

The DeepEval tests use a stand-in judge that fills whatever schema a metric asks for, so they prove the adapter
drives the installed DeepEval version correctly without a model or a network. They are skipped when the `eval`
extra is not installed.
"""

from __future__ import annotations

import importlib.util
import json
import typing
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from bicopilot import evaluation as ev
from bicopilot.config import Settings

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"


def _script(name: str):
    """A script in eval/ as a module (eval/ is not a package)."""
    spec = importlib.util.spec_from_file_location(name, EVAL_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _items(*ids: int) -> list[dict]:
    lines = (EVAL_DIR / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    by_id = {item["id"]: item for item in (json.loads(line) for line in lines if line.strip())}
    return [by_id[i] for i in ids]


def test_result_sets_compare_like_the_ci_gate():
    assert ev.compare(["a", "b"], [[1, 2.004]], ["B"], [[2.0]], False) == (True, "")  # extra column, rounding, case
    ok, why = ev.compare(["a"], [[1]], ["b"], [[1]], False)
    assert not ok and "missing columns" in why
    ok, why = ev.compare(["a"], [[1], [2]], ["a"], [[2], [1]], True)
    assert not ok and "row mismatch" in why  # order matters for a top-N
    assert ev.compare(["a"], [[1], [2]], ["a"], [[2], [1]], False) == (True, "")
    assert ev.is_ordered("SELECT c FROM t ORDER BY c DESC LIMIT 5")
    assert not ev.is_ordered("SELECT c FROM t ORDER BY c")


def test_table_text_rounds_and_says_what_it_cut():
    text = ev.table_text(["region", "revenue"], [["South", 1234.567], ["North", None], ["West", 3]], limit=2)
    assert text.splitlines() == ["region | revenue", "South | 1234.57", "North | ", "(1 more rows not shown)"]
    assert ev.table_text([], []) == ""


class StubScorer(ev.Scorer):
    name = "stub"
    metrics = ev.METRICS
    threshold = 0.7

    def score(self, case):
        values = {ev.CORRECTNESS: 0.9, ev.FAITHFULNESS: 0.5, ev.RELEVANCY: 1.0}
        return {
            m: ev.Score(values[m], values[m] >= self.threshold, "stub") for m in self.metrics if ev.scoreable(case, m)
        }


def test_a_run_scores_the_answers_and_reports_them(copilot):
    items = _items(1, 20, 51, 56, 58)  # two answers, a clarification, a refusal, a greeting
    seen = []
    scorer = StubScorer()
    cases = ev.run(copilot, items, scorer, session_id="eval-test", on_case=seen.append)
    assert [c.id for c in cases] == [1, 20, 51, 56, 58] == [c.id for c in seen]
    answered = [c for c in cases if c.status == "answered"]
    assert len(answered) == 2 and all(c.exec_ok and set(c.scores) == set(ev.METRICS) for c in answered)
    assert all(not c.scores and c.exec_ok is None for c in cases if c.status != "answered")
    assert all(c.status_ok for c in cases)
    first = answered[0]
    assert first.gold_table and first.result_table.splitlines()[0] and first.method and first.sql

    summary = ev.summarise(cases, scorer)
    assert summary["questions"] == 5 and summary["with_gold"] == 2
    assert summary["execution_accuracy"] == 1.0 and summary["status_accuracy"] == 1.0
    assert summary["metrics"][ev.CORRECTNESS] == {
        "label": "Answer correctness",
        "scored": 2,
        "judge_errors": 0,
        "mean": pytest.approx(0.9),
        "pass_rate": 1.0,
    }
    assert summary["metrics"][ev.FAITHFULNESS]["pass_rate"] == 0.0
    assert summary["performance"]["overall"]["n"] == 5 and summary["performance"]["cache_hits"] == 0

    report = ev.render_report(cases, summary, {"Model": "`fake`"})
    assert report.startswith("# LLM evaluation report") and "- Model: `fake`" in report
    assert (
        "## Answer quality (judged, pass at 0.70)" in report
        and "| Answer correctness | 2 | 0.90 | 100.0% | 0 |" in report
    )
    assert "## Latency, tokens and cost" in report and "## Execution accuracy by tag" in report
    assert "| 1 | total revenue 2017 | answered | answered | yes | 0.90 | 0.50 | 1.00 |" in report
    assert "## Tracing" not in report  # only a traced run has the section

    own = {"questions": 5, "model_calls": 12, "input_tokens": 30100, "output_tokens": 2400}
    held = {"traces": 5, "observations": 140, "cost_usd": 0.2225, "models": ["m"]} | {
        k: v for k, v in own.items() if k != "questions"
    }
    tracing = {"session": "eval-test", "environment": "eval", "server": "localhost:3000", "version": "4.97.0"}
    summary["tracing"] = tracing | {"own": own, "langfuse": held}
    traced = ev.render_report(cases, summary, {"Model": "`fake`"})
    assert "- Langfuse 4.97.0 at `localhost:3000` (self-hosted, started beside this evaluation), session" in traced
    assert "5 traces, 140 observations, 12 model calls, 30,100 tokens in, 2,400 tokens out" in traced
    assert "- This run's own count: 5 questions, 12 model calls, 30,100 tokens in, 2,400 tokens out" in traced
    assert "- The two counts of model calls and tokens agree." in traced and "priced those calls: $0.2225" in traced
    summary["tracing"] = tracing | {"own": own, "langfuse": held | {"output_tokens": 2000, "cost_usd": None}}
    differing = ev.render_report(cases, summary, {"Model": "`fake`"})
    assert "- The two counts differ" in differing and "priced those calls" not in differing
    summary["tracing"] = tracing | {"server": "cloud.langfuse.com", "own": own, "error": "URLError: timed out"}
    unread = ev.render_report(cases, summary, {"Model": "`fake`"})
    assert "at `cloud.langfuse.com`, session" in unread and "could not be read back: URLError: timed out" in unread
    del summary["tracing"]

    data = ev.to_json(cases, summary, {"Model": "fake"})
    json.dumps(data, default=str)  # serialisable as written
    assert "trace" not in data["cases"][0] and data["cases"][0]["scores"][ev.RELEVANCY]["score"] == 1.0


def test_a_run_without_a_scorer_still_measures_accuracy_and_latency(copilot):
    cases = ev.run(copilot, _items(2))
    summary = ev.summarise(cases)
    assert summary["execution_accuracy"] == 1.0 and summary["metrics"] == {}
    assert "## Answer quality" not in ev.render_report(cases, summary, {})


def _case(**overrides) -> ev.Case:
    base = {
        "id": 1,
        "question": "q",
        "tags": [],
        "expected_status": "answered",
        "status": "answered",
        "status_ok": True,
        "exec_ok": True,
        "detail": "",
        "answer": "Revenue is 10.",
        "sql": "SELECT 1",
        "result_table": "revenue\n10.00",
        "gold_table": "revenue\n10.00",
        "method": "",
        "attempts": 1,
        "critic": "pass",
        "total_ms": 5,
        "llm": "fake",
        "usage": {},
    }
    return ev.Case(**{**base, **overrides})


def test_only_answers_are_judged_and_correctness_needs_gold_rows():
    assert all(ev.scoreable(_case(), m) for m in ev.METRICS)
    assert not any(ev.scoreable(_case(status="clarify"), m) for m in ev.METRICS)
    no_gold = _case(gold_table="", exec_ok=None)
    assert not ev.scoreable(no_gold, ev.CORRECTNESS) and ev.scoreable(no_gold, ev.FAITHFULNESS)


def test_unknown_metric_is_rejected():
    with pytest.raises(ValueError, match="unknown metrics"):
        ev.DeepEvalScorer(None, ["bleu"])


# ----- DeepEval adapter (needs the `eval` extra) ---------------------------------------------------
def _fill(schema: type[BaseModel]) -> BaseModel:
    """An instance of whatever schema a metric asks the judge for: 'yes' verdicts, a score of 8 out of 10."""

    def value(name: str, annotation):
        origin, args = typing.get_origin(annotation), typing.get_args(annotation)
        if origin is typing.Literal:
            return "yes" if "yes" in args else args[0]
        if origin in (list, typing.List):  # noqa: UP006 - DeepEval's schemas use typing.List
            return [value(name, args[0])] if args else []
        if args:  # Optional[...] and unions: fill the first real member
            real = [a for a in args if a is not type(None)]
            return value(name, real[0]) if real else None
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return _fill(annotation)
        if annotation is str:
            return "yes" if name == "verdict" else f"stub {name}"
        if annotation in (int, float):
            return 8
        return True if annotation is bool else None

    return schema(**{name: value(name, f.annotation) for name, f in schema.model_fields.items()})


def _stand_in_judge(fail: bool = False):
    from deepeval.models import DeepEvalBaseLLM

    class StandInJudge(DeepEvalBaseLLM):
        def __init__(self):
            self.calls = 0

        def load_model(self):
            return self

        def get_model_name(self):
            return "stand-in-judge"

        def generate(self, prompt, schema=None):
            self.calls += 1
            if fail:
                raise RuntimeError("judge endpoint down")
            return _fill(schema) if schema is not None else "{}"

        async def a_generate(self, prompt, schema=None):
            return self.generate(prompt, schema)

    return StandInJudge()


def test_deepeval_scores_an_answer_through_the_adapter(copilot):
    pytest.importorskip("deepeval")
    copilot.cache.clear()
    case = ev.run_case(copilot, _items(1)[0])
    judge = _stand_in_judge()
    scores = ev.DeepEvalScorer(judge, threshold=0.7).score(case)
    assert set(scores) == set(ev.METRICS) and judge.calls >= 3
    assert scores[ev.CORRECTNESS].score == pytest.approx(0.8)  # G-Eval's 8 out of 10
    assert scores[ev.FAITHFULNESS].score == 1.0 and scores[ev.RELEVANCY].score == 1.0
    assert all(s.passed for s in scores.values())

    only = ev.DeepEvalScorer(_stand_in_judge(), [ev.RELEVANCY])
    assert set(only.score(case)) == {ev.RELEVANCY}
    assert only.score(_case(status="refused")) == {}  # nothing to judge


def test_a_failing_judge_is_reported_per_metric_not_raised(copilot):
    pytest.importorskip("deepeval")
    copilot.cache.clear()
    case = ev.run_case(copilot, _items(1)[0])
    scorer = ev.DeepEvalScorer(_stand_in_judge(fail=True))
    case.scores = scorer.score(case)
    assert set(case.scores) == set(ev.METRICS)
    assert all(s.score is None and s.passed is None and "judge error" in s.reason for s in case.scores.values())
    summary = ev.summarise([case], scorer)
    assert summary["metrics"][ev.CORRECTNESS] == {
        "label": "Answer correctness",
        "scored": 0,
        "judge_errors": 1,
        "mean": None,
        "pass_rate": None,
    }
    assert "| error |" in ev.render_report([case], summary, {})


def test_the_judge_uses_the_copilots_endpoint_and_falls_back_to_text(monkeypatch):
    pytest.importorskip("deepeval")
    built = {}

    class Out(BaseModel):
        reason: str

    class StubChat:
        structured_fails = False
        structured_returns_nothing = False

        def __init__(self, **kwargs):
            built.update(kwargs)

        def with_structured_output(self, schema):
            if self.structured_fails:
                raise RuntimeError("structured output not supported")
            if self.structured_returns_nothing:
                return SimpleNamespace(invoke=lambda prompt: None)  # a reply that did not parse
            return SimpleNamespace(invoke=lambda prompt: schema(reason="structured"))

        def invoke(self, prompt):
            return SimpleNamespace(content='{"reason": "text"}')

    monkeypatch.setattr("langchain_openai.ChatOpenAI", StubChat)
    settings = Settings(
        _env_file=None,
        llm_api_key="key",
        llm_base_url="https://example.openai.azure.com/openai/v1/",
        llm_model="agent-model",
        eval_judge_model="judge-model",
    )
    judge = ev.make_judge(settings)
    assert judge.get_model_name() == "judge-model"
    assert built["model"] == "judge-model" and built["api_key"] == "key"
    assert built["base_url"] == "https://example.openai.azure.com/openai/v1/"
    assert judge.generate("prompt", Out) == Out(reason="structured")
    assert judge.generate("prompt") == '{"reason": "text"}'
    StubChat.structured_fails = True
    assert judge.generate("prompt", Out) == '{"reason": "text"}'  # DeepEval parses the JSON text itself
    StubChat.structured_fails, StubChat.structured_returns_nothing = False, True
    assert judge.generate("prompt", Out) == '{"reason": "text"}'
    assert ev.make_judge(settings, "other-judge").get_model_name() == "other-judge"


# ----- command line ---------------------------------------------------------------------------------
def test_cli_runs_on_the_deterministic_path_and_refuses_to_pretend(settings, copilot, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.setenv("VECTOR_BACKEND", settings.vector_backend)
    monkeypatch.setenv("CACHE_URL", "memory")
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
    monkeypatch.setenv("AS_OF_DATE", "2018-08-31")
    for name in ("GITHUB_RUN_NUMBER", "LLM_PRICE_INPUT_PER_MTOK", "LLM_PRICE_OUTPUT_PER_MTOK"):
        monkeypatch.delenv(name, raising=False)
    llm_eval = _script("llm_eval")

    out = tmp_path / "llm_report.md"
    assert llm_eval.main(["--allow-fake", "--no-judge", "--only", "1", "3", "--out", str(out)]) == 0
    report = out.read_text(encoding="utf-8")
    assert "**Execution accuracy: 100.0%**" in report and "not a model result" in report
    assert "- Prices: not configured" in report and "- Run:" not in report  # no price, and not a CI run
    assert "- Retrieval: embeddings `hash`" in report and "- Question set: `eval/questions.jsonl`" in report
    assert json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["summary"]["questions"] == 2
    assert "execution accuracy 100.0% on 2" in capsys.readouterr().out

    # the held-out set goes through the same harness, and the report says which set it was
    held_out = ["--questions", str(EVAL_DIR / "holdout.jsonl"), "--only", "101", "146"]
    assert llm_eval.main(["--allow-fake", "--no-judge", *held_out, "--out", str(out)]) == 0
    report = out.read_text(encoding="utf-8")
    assert "- Question set: `eval/holdout.jsonl`" in report and "- Questions: 2 (1 with gold SQL)" in report
    capsys.readouterr()

    assert llm_eval.main(["--allow-fake", "--no-judge", "--only", "1", "--min-exec", "1.1", "--out", str(out)]) == 1
    assert llm_eval.main(["--only", "1", "--out", str(out)]) == 2  # no model: nothing to evaluate
    assert llm_eval.main(["--allow-fake", "--only", "1", "--out", str(out)]) == 2  # a judge needs a model too
    assert "No model configured" in capsys.readouterr().err


def test_report_header_names_the_prices_and_the_run():
    llm_eval = _script("llm_eval")
    assert "not configured" in llm_eval.prices_label(Settings(_env_file=None))
    priced = Settings(_env_file=None, llm_price_input_per_mtok=4, llm_price_output_per_mtok=20)
    label = llm_eval.prices_label(priced)
    assert label.startswith("$4 in, $20 out per million tokens") and "cached-input discounts are not applied" in label
    assert llm_eval.prices_label(Settings(_env_file=None, llm_price_input_per_mtok=0.075)).startswith(
        "$0.075 in, $0 out"
    )

    assert llm_eval.run_label({}) is None  # a laptop run has no run to name
    env = {
        "GITHUB_RUN_NUMBER": "7",
        "GITHUB_RUN_ID": "123",
        "GITHUB_WORKFLOW": "LLM evaluation",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "wenjun78/bicopilot",
        "GITHUB_SHA": "abcdef0123456789",
    }
    assert llm_eval.run_label(env) == (
        "GitHub Actions, [LLM evaluation run 7](https://github.com/wenjun78/bicopilot/actions/runs/123), "
        "commit `abcdef0`"
    )
    assert llm_eval.run_label({"GITHUB_RUN_NUMBER": "7", "GITHUB_RUN_ID": "123"}) == "GitHub Actions, workflow run 7"


# ----- redaction before the report is committed ---------------------------------------------------------
def test_redaction_removes_credentials_and_leaves_prose_alone(tmp_path, monkeypatch, capsys):
    redact = _script("redact")
    key = "abcd1234efgh5678ijkl"
    env = {"LLM_API_KEY": key, "LANGFUSE_SECRET_KEY": "", "CACHE_URL": "memory"}
    noisy = (
        f"401 with key {key}. Incorrect API key provided: sk-proj-********************AbCd. "
        "Langfuse pk-lf-0123456789abcdef. Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload-part"
    )
    clean = redact.redact(noisy, env)
    assert key not in clean and "[LLM_API_KEY]" in clean
    assert "sk-proj" not in clean and "pk-lf" not in clean and "eyJhbGci" not in clean
    assert clean.count("[redacted key]") == 2 and "Bearer [redacted]" in clean

    prose = "A risk-adjusted, task-oriented answer: ask-me-anything about sk-8, pk and memory use. | 0.92 | yes |"
    assert redact.redact(prose, env) == prose  # ordinary words, an empty secret and a short value change nothing

    path = tmp_path / "llm_eval.log"
    path.write_text(noisy, encoding="utf-8")
    untouched = tmp_path / "llm_report.md"
    untouched.write_text(prose, encoding="utf-8")
    monkeypatch.setenv("LLM_API_KEY", key)
    assert redact.main([str(path), str(untouched)]) == 0
    assert key not in path.read_text(encoding="utf-8") and untouched.read_text(encoding="utf-8") == prose
    out = capsys.readouterr().out
    assert "llm_eval.log: redacted" in out and "llm_report.md: clean" in out
    assert redact.main([]) == 2
