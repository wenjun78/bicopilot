# Model lab results

Run 5 ([Actions run 49217812109](https://github.com/wenjun78/bicopilot/actions/runs/49217812109)), commit `63e0209`, 14 December 2026, on a GitHub-hosted runner without a GPU.

Written by `experiments/olist-model-lab/report.py` from the JSON files beside it; nothing is typed in by hand.

## Model-written SQL, before and after training

Each query the model wrote went through the application's SQL guard, ran on the 99,441-order Olist
warehouse and was compared with the reference query's rows by the benchmark's own comparator.

| | Valid SQL before | Right rows before | Valid SQL after | Right rows after |
|---|---|---|---|---|
| LoRA (FP32 base) | 2 of 12 | 0 of 12 | 10 of 12 | **5 of 12** |
| QLoRA (NF4 4-bit base) | 6 of 12 | 1 of 12 | 10 of 12 | **7 of 12** |

Questions with the right rows after training, by benchmark id. LoRA: 3, 4, 8, 38, 42. QLoRA: 1, 3, 4, 6, 8, 27, 42.

## Training

| | LoRA | QLoRA |
|---|---|---|
| Base model | `Qwen/Qwen2.5-Coder-0.5B-Instruct` at `ea3f2471cf1b` | `Qwen/Qwen2.5-Coder-0.5B-Instruct` at `ea3f2471cf1b` |
| Trainable parameters | 270,336 of 494,303,104 (0.0547%) | 270,336 of 494,303,104 (0.0547%) |
| 4-bit NF4 layers | 0 | 168 (double quantisation) |
| Training pairs / optimiser steps | 48 / 48 | 48 / 48 |
| Training loss, first to last step | 0.1391 to 0.0019 | 0.1707 to 0.0006 |
| Loss on the 12 reference queries, before to after | 0.2908 to 0.2877 | 0.2551 to 0.2878 |
| Adapter tensors updated / frozen tensors unchanged | 96 / 290 | 96 / 290 |
| Peak process memory | 5,530 MiB | 4,361 MiB |
| Wall time, with both evaluations | 413 s | 799 s |

QLoRA's peak process memory was 21% below LoRA's in this run.

## The merged LoRA checkpoint served by vLLM

The LoRA adapter is merged into the FP32 weights and served by vLLM's CPU image through its
OpenAI-compatible API, with prefix caching on. One warm-up request, four sent at once, then the rest.

| | |
|---|---|
| Requests | 12 |
| Right rows through the server | 5 of 12 (ids 3, 4, 8, 38, 42) |
| Most requests running at once | 4 |
| Prefix cache, over the four concurrent requests | 1,024 of 1,707 prompt tokens reused (59.99%) |
| Peak KV-cache use | 2.9% of the cache |
| Output with four requests in flight | 20.7 tokens a second |
| Latency per request | median 9.1 s, longest 18.1 s |

## BI Copilot's own graph on the served model

4 of 4 questions were answered with the right rows by
the application's LangGraph path talking to the served model, with JSON-schema constrained output and the
fallback to the built-in model switched off. The SQL here is the compiler's, as in the application.

| Benchmark id | Status | Right rows | Model calls |
|---|---|---|---|
| 1 | answered | yes | 2 |
| 3 | answered | yes | 2 |
| 4 | answered | yes | 2 |
| 6 | answered | yes | 2 |

## How to read this

- **Scale.** A 0.5B-parameter public model, trained and served on a CPU runner. Nothing here says how a 7B
  model on a GPU behaves.
- **The questions.** Twelve benchmark questions, fixed before training. They belong to the set the semantic
  compiler was developed against: a development set, not an unseen holdout. The 48 training pairs are written
  by the compiler for other states and quarters, and no benchmark question or reference query is among them.
- **Who writes the SQL.** In the first three sections the model writes it, from the question, the governed
  definitions and the resolved plan. In the application the compiler writes it; the graph test at the end runs
  the application that way, with the served model writing the analysis and the critique.
- **One run per mode**, with fixed seeds. Peak memory is the whole training process on a shared runner and
  moves by a few percent between runs.
- **The application is not changed by this.** Its deployed model path stays as it was; the lab reaches the
  graph through a setting (`LLM_VLLM_GUIDED_JSON`) that is off unless set.
