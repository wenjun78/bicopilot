"""Real LoRA and NF4 QLoRA adaptation on BI Copilot Olist SQL supervision."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import resource
import time
from pathlib import Path

import torch
from olist_task import MODEL, REVISION, datasets, messages, score, summary, warehouse
from peft import LoraConfig, TaskType, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, set_seed


def prompt_ids(tokenizer, sem, item):
    return tokenizer.apply_chat_template(
        messages(sem, item), tokenize=True, add_generation_prompt=True, return_tensors="pt"
    )


def encode(tokenizer, sem, item):
    p = prompt_ids(tokenizer, sem, item)
    t = tokenizer(item["gold_sql"].strip() + tokenizer.eos_token, add_special_tokens=False, return_tensors="pt")[
        "input_ids"
    ]
    ids = torch.cat([p, t], dim=1)
    labels = torch.cat([torch.full_like(p, -100), t], dim=1)
    return {"input_ids": ids, "attention_mask": torch.ones_like(ids), "labels": labels}


def evaluate(model, tokenizer, sem, settings, engine, items, stage):
    evaluation_mode(model)
    cases = []
    with torch.no_grad():
        for item in items:
            ids = prompt_ids(tokenizer, sem, item)
            output = model.generate(
                input_ids=ids,
                attention_mask=torch.ones_like(ids),
                do_sample=False,
                max_new_tokens=160,
                use_cache=True,
                pad_token_id=tokenizer.eos_token_id,
            )
            generated = tokenizer.decode(output[0, ids.shape[1] :], skip_special_tokens=True).strip()
            result = score(settings, engine, item, generated)
            cases.append(result)
            print(stage, json.dumps(result), flush=True)
    return summary(cases)


def evaluation_mode(model):
    model.eval()
    # CPU Linear4bit.eval() can permanently repack weights into an inference-only
    # AVX512 layout. Keep just those linear modules in their training layout
    # for comparable no-grad evaluation and subsequent gradient-based training.
    # Linear layers have no dropout; all other model modules remain in eval mode.
    import bitsandbytes as bnb

    for module in model.modules():
        if isinstance(module, bnb.nn.Linear4bit):
            module.train()


def mean_loss(model, batches):
    evaluation_mode(model)
    with torch.no_grad():
        return sum(float(model(**batch).loss) for batch in batches) / len(batches)


def digest(tensor):
    return hashlib.sha256(tensor.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["lora", "qlora"], required=True)
    ap.add_argument("--steps", type=int, default=48)
    args = ap.parse_args()
    started = time.monotonic()
    torch.set_num_threads(4)
    set_seed(42)
    settings, engine, sem = warehouse()
    train_items, eval_items = datasets(settings, engine, sem)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
    kwargs = {"torch_dtype": torch.float32, "device_map": {"": "cpu"}}
    if args.mode == "qlora":
        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float32,
        )
    base = AutoModelForCausalLM.from_pretrained(MODEL, revision=REVISION, **kwargs)
    revision = getattr(base.config, "_commit_hash", None)
    quantized = []
    if args.mode == "qlora":
        import bitsandbytes as bnb

        quantized = [m for m in base.modules() if isinstance(m, bnb.nn.Linear4bit)]
        assert quantized and getattr(base, "is_loaded_in_4bit", False), "No real 4-bit layers"
        assert all(m.weight.quant_state is not None and m.weight.quant_state.quant_type == "nf4" for m in quantized), (
            "NF4 weights not initialized"
        )
        assert all(m.weight.quant_state.nested for m in quantized), "Double quantization not active"
        base = prepare_model_for_kbit_training(base, use_gradient_checkpointing=False)
        # The embedding outputs, not their frozen weights, need gradients on the CPU
        # training path; otherwise bitsandbytes may select an inference-only GEMM path.
        base.enable_input_require_grads()
    base.config.use_cache = False
    model = get_peft_model(
        base,
        LoraConfig(
            r=4,
            lora_alpha=8,
            lora_dropout=0.0,
            target_modules=["q_proj", "v_proj"],
            task_type=TaskType.CAUSAL_LM,
            bias="none",
        ),
    )
    trainable, total = model.get_nb_trainable_parameters()
    assert 0 < trainable / total < 0.01
    params = {n: p for n, p in model.named_parameters() if p.requires_grad}
    assert all("lora_" in n for n in params), "Non-adapter weights trainable"
    frozen = {n: p for n, p in model.named_parameters() if not p.requires_grad}
    # Fingerprint every frozen parameter, including packed 4-bit storage.
    before_frozen = {n: digest(p) for n, p in frozen.items()}
    before_adapter = {n: digest(p) for n, p in params.items()}
    train = [encode(tokenizer, sem, item) for item in train_items]
    heldout = [encode(tokenizer, sem, item) for item in eval_items]
    # Initial adapters are zero-output: this is the same pretrained base at the same precision.
    before = mean_loss(model, heldout)
    base_results = evaluate(model, tokenizer, sem, settings, engine, eval_items, "BASE")
    opt = torch.optim.AdamW(params.values(), lr=5e-4)
    losses = []
    model.train()
    for step in range(args.steps):
        opt.zero_grad(set_to_none=True)
        loss = model(**train[step % len(train)]).loss
        assert math.isfinite(float(loss.detach()))
        loss.backward()
        assert all(p.grad is None for p in frozen.values())
        assert any(p.grad is not None and torch.count_nonzero(p.grad).item() > 0 for p in params.values())
        opt.step()
        losses.append(float(loss.detach()))
        print(f"{args.mode} step {step + 1}: loss={losses[-1]:.6f}", flush=True)
    after = mean_loss(model, heldout)
    adapted_results = evaluate(model, tokenizer, sem, settings, engine, eval_items, "ADAPTED")
    assert math.isfinite(before) and math.isfinite(after)
    assert all(digest(p) == before_frozen[n] for n, p in frozen.items()), "Frozen weight changed"
    changed = sum(digest(p) != before_adapter[n] for n, p in params.items())
    assert changed > 0, "Adapter weights did not update"
    out = Path("model-lab-results")
    out.mkdir(exist_ok=True)
    adapter = out / (args.mode + "-adapter")
    model.save_pretrained(adapter)
    probe = heldout[0]
    with torch.no_grad():
        expected = model(**probe).logits.detach().clone()
    model.load_adapter(str(adapter), adapter_name="reloaded", is_trainable=False)
    model.set_adapter("reloaded")
    evaluation_mode(model)
    with torch.no_grad():
        actual = model(**probe).logits
    diff = float((expected - actual).abs().max())
    assert torch.allclose(expected, actual, atol=1e-5, rtol=1e-5), f"Reload mismatch: {diff}"
    report = {
        "status": "PASS",
        "mode": args.mode,
        "model": MODEL,
        "model_revision": revision,
        "device": "cpu",
        "train_examples": len(train),
        "heldout_examples": len(heldout),
        "optimizer_steps": args.steps,
        "trainable_parameters": trainable,
        "total_logical_parameters": total,
        "trainable_percent": 100 * trainable / total,
        "nf4_layers": len(quantized),
        "double_quantization": bool(quantized),
        "adapter_tensors_updated": changed,
        "frozen_tensors_unchanged": len(frozen),
        "heldout_loss_before": before,
        "heldout_loss_after": after,
        "train_loss_first": losses[0],
        "train_loss_last": losses[-1],
        "adapter_reload_max_logit_error": diff,
        "peak_process_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "wall_seconds": time.monotonic() - started,
        "warehouse_orders": 99441,
        "base_execution": base_results,
        "adapted_execution": adapted_results,
        "scope": "Actual Olist task, generated governed supervision, fixed 12-case existing benchmark subset; no production replacement.",
    }
    print("MODEL_LAB_RESULT " + json.dumps(report), flush=True)
    (out / (args.mode + ".json")).write_text(json.dumps(report, indent=2) + "\n")
    if args.mode == "lora":
        # Serve the exact trained adapter via a merged checkpoint on the CPU vLLM backend.
        # This is merged FP32 LoRA, not native adapter hot-swapping or QLoRA inference.
        model.set_adapter("default")
        merged = model.merge_and_unload(adapter_names=["default"])
        merged.save_pretrained(out / "olist-lora-merged", safe_serialization=True)
        tokenizer.save_pretrained(out / "olist-lora-merged")


if __name__ == "__main__":
    main()
