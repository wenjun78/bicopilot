# Model lab: LoRA, QLoRA and vLLM on the Olist NL-to-SQL task

A side experiment, not part of the application. It asks a question BI Copilot's answer path does not: can a
small open model be taught to write this warehouse's SQL, and can the result be served? The application keeps
writing SQL with its compiler and keeps the model it is deployed with; nothing in it depends on this folder.

## What it does

1. **`train.py`** fine-tunes `Qwen/Qwen2.5-Coder-0.5B-Instruct` (a pinned revision) on a CPU, twice:
   - **LoRA** on the FP32 model, rank 4 on the attention `q_proj` and `v_proj` matrices;
   - **QLoRA**, the same adapters on the model loaded in 4-bit NF4 with double quantisation.

   Before and after training, the model writes SQL for 12 benchmark questions. Each query goes through the
   application's SQL guard, runs on the 99,441-order warehouse and is compared with the reference query's rows
   by the benchmark's own comparator.
2. **`serve.py`** queries the LoRA checkpoint, merged into the base weights and served by vLLM's CPU image
   through its OpenAI-compatible API: the same 12 questions, four of them sent at once, with vLLM's own counters
   read for requests in flight, KV-cache use and prefix-cache reuse. It then runs four questions through BI
   Copilot's LangGraph path against that server, with the fallback to the built-in model switched off.
3. **`report.py`** turns the JSON reports into notices on the run and into `RESULTS.md`.

## Results

Run 5, 14 December 2026 ([Actions run 49217812109](https://github.com/wenjun78/bicopilot/actions/runs/49217812109)).
The full report and the JSON it was written from are in [`results/`](results/RESULTS.md).

| | LoRA | QLoRA |
|---|---|---|
| Right rows on the 12 questions, before training | 0 | 1 |
| Right rows on the 12 questions, after training | **5** | **7** |
| Valid SQL, before and after | 2, then 10 | 6, then 10 |
| Trainable parameters | 270,336 of 494,303,104 (0.0547%) | the same |
| Peak process memory | 5,530 MiB | 4,361 MiB (21% lower) |

Served by vLLM, the merged LoRA checkpoint returned the same 5 of 12. Four requests ran at once, 1,024 of the
1,707 prompt tokens in that batch came from the prefix cache (59.99%), and output ran at 20.7 tokens a second.
BI Copilot's graph answered 4 of 4 questions on the served model.

The verification run of 13 December
([Actions run 49173800720](https://github.com/wenjun78/bicopilot/actions/runs/49173800720), figures in its
notices) gave the same counts: 0 to 5 and 1 to 7 of 12, and 1,024 of 1,707 cached tokens. Memory and timing
move a little between runs (5,585 and 4,397 MiB there).

## Run it

On GitHub: Actions, **Model lab (LoRA, QLoRA, vLLM)**, Run workflow. It needs no secret, takes about
20 minutes, and pushes its reports to a branch named `model-lab-report/<run number>`.

Locally, on Linux with about 6 GB of free memory (Docker is needed for the serving half only):

```bash
pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
pip install -e '.[dev]' -r experiments/olist-model-lab/requirements.txt
python data/build_olist.py
python experiments/olist-model-lab/train.py --mode lora
python experiments/olist-model-lab/train.py --mode qlora
# serving: start the vLLM container as .github/workflows/olist-model-lab.yml does, then
python experiments/olist-model-lab/serve.py
python experiments/olist-model-lab/report.py --markdown model-lab-results/RESULTS.md
```

The model revision, the library versions (`requirements.txt`), the vLLM image and the seeds are pinned.

## What keeps it honest

- **Training data.** 48 question and SQL pairs written by the semantic compiler for states and quarters the
  benchmark does not use, each run against the warehouse and kept only if it returns data. No benchmark question
  and no reference query is among them; `olist_task.py` asserts it.
- **Test questions.** Twelve benchmark questions (ids 1, 3, 4, 6, 8, 12, 17, 27, 30, 38, 42, 43), fixed before
  training. The prompt carries the question, the governed definitions and the resolved plan, never the
  reference SQL.
- **Like for like.** LoRA is compared with the FP32 model, QLoRA with the same 4-bit model it trains on.
- **Checks inside the run.** `train.py` fingerprints every frozen tensor before and after training and fails if
  one changed, fails if no adapter tensor changed, and reloads the saved adapter to confirm it gives the same
  logits. `serve.py` fails unless at least two requests ran at once and the prefix cache was hit.
- **Failures are reported.** No accuracy target is asserted; the report carries every generated query, right
  or wrong.

## What it does not show

- **Scale.** A 0.5B model on a CPU. Nothing here says how a 7B model on a GPU behaves.
- **Generalisation.** The 12 questions belong to the set the compiler was developed against: a development set,
  not an unseen holdout.
- **A replacement for the application's path.** 5 and 7 of 12 is far below the compiler, which writes the SQL
  in the application. The lab shows the method end to end, not a model to deploy.
- **QLoRA serving.** Only the merged FP32 LoRA checkpoint is served.

## The application is untouched

- The lab's libraries are installed in its own job from `requirements.txt`; the application and its Docker
  image gain no dependency.
- The graph test reaches the application through one setting, `LLM_VLLM_GUIDED_JSON` (JSON-schema constrained
  output with a token budget and one validation retry, for vLLM). It is off unless set, and
  `test_guided_json.py` checks both that default and that the provider path is the one it was with it off.
  CI runs those tests as their own step; the application's own suite in `tests/` is unchanged.
