"""Unit tests for the opt-in vLLM JSON contract (real model tests are in the Olist lab)."""

from types import SimpleNamespace

import pytest

from bicopilot.llm import AnalysisOut, CriticOut, OpenAILLM
from bicopilot.usage import track


class StubClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def bind(self, **kwargs):
        self.calls.append(kwargs)
        return self

    def invoke(self, messages):
        return next(self.responses)


def response(content, finish="stop"):
    return SimpleNamespace(
        content=content,
        response_metadata={"finish_reason": finish},
        usage_metadata={"input_tokens": 20, "output_tokens": 10},
    )


def provider(*responses):
    llm = OpenAILLM.__new__(OpenAILLM)
    llm.client = StubClient(responses)
    llm.vllm_guided_json = True
    llm.last_usage = {}
    return llm


def test_truncated_summary_retries_and_counts_both_calls():
    llm = provider(response('{"summary":"unfinished', "length"), response('{"summary":"12 customers."}'))
    with track() as usage:
        out = llm.structured("analyze", AnalysisOut, "system", "rows", {"compiler_authoritative": True})
    assert out.summary == "12 customers."
    assert usage.model_calls == 2 and usage.output_tokens == 20
    assert [c["max_tokens"] for c in llm.client.calls] == [384, 768]
    contract = llm.client.calls[0]["extra_body"]["structured_outputs"]["json"]
    assert contract["required"] == ["summary"] and not contract["additionalProperties"]


def test_invalid_output_never_becomes_fake_success():
    llm = provider(response("not json"), response('{"summary":""}'))
    with pytest.raises(RuntimeError, match="after two attempts"), track() as usage:
        llm.structured("analyze", AnalysisOut, "system", "rows", {"compiler_authoritative": True})
    assert usage.model_calls == 2


def test_critic_uses_schema_and_keeps_revision_hint():
    llm = provider(response('{"verdict":"revise","reason":"Wrong period","fix_hint":"Use 2017"}'))
    out = llm.structured("critic", CriticOut, "system", "rows", {})
    assert out.verdict == "revise" and out.fix_hint == "Use 2017"
    contract = llm.client.calls[0]["extra_body"]["structured_outputs"]["json"]
    assert not contract["additionalProperties"]


def test_non_authoritative_analysis_retains_method_and_full_schema():
    llm = provider(response('{"summary":"12 customers.","method":"Distinct customer keys."}'))
    out = llm.structured("analyze", AnalysisOut, "system", "rows", {"compiler_authoritative": False})
    assert out.method == "Distinct customer keys."
    contract = llm.client.calls[0]["extra_body"]["structured_outputs"]["json"]
    assert "method" in contract["properties"] and "chart" in contract["properties"]
