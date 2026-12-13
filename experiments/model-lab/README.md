# Model adaptation and serving validation lab

Optional, isolated experiment. Uses an ungated public Qwen2.5-Coder-0.5B-Instruct model and synthetic text-to-SQL examples on ordinary CPU GitHub Actions runners. No enterprise data, no API keys, no hosted GPU, no changes to the live BI Copilot deployment.

- LoRA: rank-4 query/value projection adapters; actual backward/optimizer steps; all base parameters frozen; parameter counts, held-out loss, changed adapter tensors, and checkpoint reload equivalence.
- QLoRA: same training path with real bitsandbytes NF4 4-bit layers and nested quantization, verified at runtime.
- vLLM: pinned official CPU image, actual OpenAI-compatible completions, four concurrent requests after a warm-up, Prometheus scheduler concurrency and KV-prefix cache reuse counters, latency and throughput.

The training dataset is deliberately tiny and independent of the BI Copilot 60-question benchmark. Held-out loss is diagnostic, not evidence of broad accuracy. Results do not demonstrate training a 7B model, GPU inference, enterprise deployment, or throughput at scale. A claim is verified only if its corresponding job completes successfully. Read the job logs and summaries; no fake provider or mocked inference is accepted.

CPU compatibility note: bitsandbytes may repack Linear4bit weights for AVX512 inference during eval mode. The lab keeps just quantized linear layers in the training layout during no-gradient evaluation; dropout and other layers still use evaluation mode. This avoids altering model weights or bypassing the actual quantized backward path. The initial attempts and failures remain in the Actions history.
