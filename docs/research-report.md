# SJN Grammar 0.1.0 research report

## What was measured

The comparative run used **Qwen2.5-0.5B-Instruct** on Windows and PyTorch CPU with four threads, batch size one, greedy decoding, a 16-token cap, and one warm-up followed by three recorded repetitions per configuration. The same pinned model, tokenizer, chat template, and generation loop were used for all paths. SJN optimized used trie and packed masks with memoization disabled for the run. Mask-only ablations from Phase 5 separately show the effect of repeating identical parser states. [Model snapshot](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775) · [Mask ablations](mask-optimization.md)

The independent JSON parser rejects duplicate keys and non-JSON constants. A Draft 2020-12 validator and a strict Pydantic model score schema and application validity separately. Semantic exactness compares the validated object with the expected answer. Completion in this report means a complete schema-valid output, including when the token budget ends on valid output. A separate column in the raw data records whether EOS ended the run.

These workloads share the same structural JSON targets. The competing implementations' permitted token languages can differ, particularly around whitespace and alternative spellings. Their timings characterize these configurations. They do not establish a ranking on a formally identical accepted language. The independent mask audit compares exact decisions between the SJN implementations for which the language is defined to be identical.

## Results

| Path | Classification median | Valid classification outputs | Nested extraction median | Valid nested outputs |
| --- | ---: | ---: | ---: | ---: |
| Unconstrained Hugging Face | 1.259 s | 0/3 | 1.271 s | 0/3 |
| SJN exhaustive | 22.545 s | 3/3 | 62.540 s | 0/3 |
| SJN optimized | 3.526 s | 3/3 | 6.948 s | 0/3 |
| XGrammar | 1.823 s | 3/3 | 2.654 s | 0/3 |
| Outlines | 1.490 s | 3/3 | 1.964 s | 3/3 |
| LM Format Enforcer | 1.850 s | 3/3 | 2.740 s | 0/3 |

All schema-valid responses on these two prompts passed strict Pydantic validation and matched the expected value. Unconstrained output included Markdown fences and was scored as generated. SJN, XGrammar, and LM Format Enforcer spent the remaining nested-extraction budget on legal whitespace and ended with incomplete JSON. Outlines completed the nested object. This illustrates a distinction between prefix safety and completion under a finite budget. The run provides no broader estimate of model accuracy or competitor rankings.

On the measured classification prompt, the SJN trie path lowered median elapsed generation from 22.545 s to 3.526 s at the same number of emitted tokens. The nested SJN paths also emitted the same number of tokens, but both failed completion. The generated chart uses only recorded timings. The small number of repetitions makes P95 and P99 descriptive sample values.

The mask audit recorded 193,536 decisions across 27 synthetic masks and found zero false allows and zero false rejects relative to the exhaustive implementation. This is an equivalence check over those workloads. It does not estimate competitor token error rates.

The raw report includes time to first token, mean inter-token latency, wall time, throughput, processor setup and step timings, and sampled process RSS. The run used a single model size and no CUDA. Process RSS includes the loaded model and prior allocations, and is not an incremental allocation benchmark. The Outlines run reported a TorchInductor compilation error in the sandbox and completed via its available fallback. The recorded installed SDK version was the pre-release distribution. The run imported the in-tree SDK source.

[Raw model trials and metadata (JSON)](../benchmarks/reports/phase7-model-cpu.json) · [Raw model trials (CSV)](../benchmarks/reports/phase7-model-cpu.csv) · [Latency and validity plot](../benchmarks/reports/phase7-model-cpu.png)

[Mask audit (JSON)](../benchmarks/reports/phase7-mask-audit.json) · [Mask audit (CSV)](../benchmarks/reports/phase7-mask-audit.csv)

## Reproduce

Install the development and benchmark extras. Use the pinned local Qwen snapshot described in [model integration](model-integration.md). The Windows CPU requirements pin the competitor and tokenizer versions used in the run. Install a compatible CPU PyTorch build separately. [PyTorch CPU wheels](https://pytorch.org/get-started/locally/)

```shell
python -m pip install -e ".[dev,benchmark]"
python -m pip install -r benchmarks/requirements-windows-cpu.txt
python benchmarks/model_benchmark.py --model-dir build/phase3-qwen-model --repeat 3 --warmup 1 --max-tokens 16 --output build/phase7-model-cpu
python benchmarks/plot_results.py build/phase7-model-cpu.json build/phase7-model-cpu.png
python benchmarks/verify_masks.py --output build/phase7-mask-audit
```

Use `--variants` to select available integrations. A missing or incompatible implementation is recorded as a setup or trial error and does not receive a timing result. [XGrammar integration](https://xgrammar.mlc.ai/docs/latest/start/quick_start.html) · [Outlines API](https://dottxt-ai.github.io/outlines/latest/api_reference/) · [LM Format Enforcer integration](https://github.com/noamgat/lm-format-enforcer)
