# SQL and answer quality regression

The 12 December model benchmark scored 44/50 strict execution (88%) and 0.82 judged correctness. All six failed cases had a second SQL execution after the initial compiled query: 38/39/42/43 reversed chronological ordering, and 17/30 changed the governed order-item grain to a deduplicated order grain. Those two grains answer different questions; the public benchmark defines the item-grain metric.

Changes:
- Protect a fully resolved compiler contract after successful execution; the model critic can still repair flexible/model-written SQL, but cannot replace an authoritative query with a different definition.
- Never silently widen a time filter on the no-key repair path.
- Render factual figures, group labels, extrema, chart axes and concise details from actual executed rows. Preserve nulls and currency/percent units, do not sum non-additive metrics. The LLM still participates in the analytical and critic stages; its unsupported numerical prose is not presented as fact.
- Document item-grain semantics and chronological ordering for model-written SQL. Invalidate old answer cache entries.
- Six adversarial regression tests simulate a model that invents numbers and insists on changing SQL. Extra tests cover nulls, units and comparisons.

Validation: unchanged questions, gold SQL, execution comparison and DeepEval criteria. The focused real-model regression and the full 60-question run are separate from the December 12 baseline. Do not claim improved metrics before these runs complete; the target cases are development regressions, not a new unseen holdout.

Outcome: [LLM evaluation run 6](https://github.com/wenjun78/bicopilot/actions/runs/49116234642) (13 December 2026, all 60 questions, `gpt-5.6-sol`) scored 50/50 strict execution, 0.97 judged correctness, 0.98 faithfulness and 0.99 relevancy with no repair loop; the report is `eval/llm_report.md`. All 50 gold-SQL cases resolve to compiled SQL, so this shows the model path no longer damages a correct query, not that the model writes correct SQL.
