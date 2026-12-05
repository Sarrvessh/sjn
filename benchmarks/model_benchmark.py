"""Compare generation paths on the same local Hugging Face model."""

import argparse
import csv
import json
import os
import platform
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from math import ceil
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from typing import Any, Literal

from competitors import Factory, competitor

from sjn_grammar import GrammarEngine, HuggingFaceTokenizerAdapter, MaskCacheConfig
from sjn_grammar.decoding.logits import GrammarLogitsProcessor

REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
VARIANTS = (
    "unconstrained",
    "sjn-reference",
    "sjn-optimized",
    "xgrammar",
    "outlines",
    "lm-format-enforcer",
)


@dataclass(frozen=True)
class Workload:
    name: str
    schema: dict[str, Any]
    prompt: str
    expected: dict[str, Any]
    model_type: type[Any]


def workloads() -> tuple[Workload, ...]:
    from pydantic import BaseModel, ConfigDict

    class Label(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        label: Literal["positive", "negative"]

    class Quantities(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        count: Literal[7, 9]

    class Record(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        result: Quantities

    # Inline the few assertions used by all six paths.
    return (
        Workload(
            "classification",
            {
                "type": "object",
                "properties": {"label": {"enum": ["positive", "negative"]}},
                "required": ["label"],
                "additionalProperties": False,
            },
            'Classify "The service was wonderful." as positive or negative. '
            'Return only a compact JSON object with the key "label".',
            {"label": "positive"},
            Label,
        ),
        Workload(
            "nested_extraction",
            {
                "type": "object",
                "properties": {
                    "result": {
                        "type": "object",
                        "properties": {"count": {"enum": [7, 9]}},
                        "required": ["count"],
                        "additionalProperties": False,
                    }
                },
                "required": ["result"],
                "additionalProperties": False,
            },
            'Extract the count from "The stockroom has seven filters." '
            "Return only compact JSON with a result object containing "
            "the numeric count.",
            {"result": {"count": 7}},
            Record,
        ),
    )


class ClockStreamer:
    def __init__(self) -> None:
        self.timestamps: list[float] = []
        self._prompt = True

    def put(self, _token: Any) -> None:
        if self._prompt:
            self._prompt = False
        else:
            self.timestamps.append(perf_counter())

    def end(self) -> None:
        pass


class TimedProcessor:
    def __init__(self, processor: Any) -> None:
        self.processor = processor
        self.seconds: list[float] = []

    def __call__(self, input_ids: Any, scores: Any) -> Any:
        start = perf_counter()
        try:
            return self.processor(input_ids, scores)
        finally:
            self.seconds.append(perf_counter() - start)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON keys")
    return obj


def _constant(_: str) -> None:
    raise ValueError("non-JSON number")


def score(text: str, work: Workload) -> dict[str, bool]:
    from jsonschema import Draft202012Validator
    from pydantic import ValidationError

    try:
        parsed = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except ValueError:
        return dict.fromkeys(
            ("syntax_valid", "schema_valid", "pydantic_valid", "semantic_exact"), False
        )
    schema_valid = Draft202012Validator(work.schema).is_valid(parsed)
    try:
        work.model_type.model_validate_json(text)
        pydantic_valid = True
    except ValidationError:
        pydantic_valid = False
    return {
        "syntax_valid": True,
        "schema_valid": schema_valid,
        "pydantic_valid": pydantic_valid,
        "semantic_exact": schema_valid and parsed == work.expected,
    }


def prepare(
    name: str,
    work: Workload,
    model: Any,
    tokenizer: Any,
    adapter: HuggingFaceTokenizerAdapter,
) -> Factory:
    if name == "unconstrained":
        return lambda _: None
    if not name.startswith("sjn-"):
        return competitor(name, model, tokenizer, work.schema)
    engine = GrammarEngine.from_json_schema(work.schema)
    optimizer = None
    if name == "sjn-optimized":
        optimizer = engine.mask_optimizer(adapter, cache=MaskCacheConfig(0, 0, 0, 0))
    return lambda width: GrammarLogitsProcessor(
        engine, adapter, prompt_width=width, optimizer=optimizer
    )


def run_trial(
    torch: Any,
    model: Any,
    tokenizer: Any,
    factory: Factory,
    work: Workload,
    *,
    max_tokens: int,
    device: str,
    seed: int,
    process: Any,
) -> dict[str, Any]:
    from transformers import LogitsProcessorList

    prompt = tokenizer.apply_chat_template(
        [{"role": "user", "content": work.prompt}],
        tokenize=False,
        add_generation_prompt=True,
    )
    inputs = tokenizer(prompt, return_tensors="pt").to(device)
    width = inputs.input_ids.shape[-1]
    start = perf_counter()
    processor = factory(width)
    processor_seconds = perf_counter() - start
    timed = None if processor is None else TimedProcessor(processor)
    processors = LogitsProcessorList([] if timed is None else [timed])
    streamer = ClockStreamer()
    stop = Event()
    rss = [process.memory_info().rss]

    def sample_memory() -> None:
        while not stop.wait(0.025):
            rss.append(process.memory_info().rss)

    watcher = Thread(target=sample_memory, daemon=True)
    torch.manual_seed(seed)
    if device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats(device)
    watcher.start()
    start = perf_counter()
    try:
        with torch.inference_mode():
            result = model.generate(
                **inputs,
                max_new_tokens=max_tokens,
                do_sample=False,
                num_beams=1,
                temperature=None,
                top_k=None,
                top_p=None,
                repetition_penalty=1.0,
                streamer=streamer,
                logits_processor=processors,
            )
        wall = perf_counter() - start
    finally:
        rss.append(process.memory_info().rss)
        stop.set()
        watcher.join()
    token_ids = result[0][width:].tolist()
    text = tokenizer.decode(
        token_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False
    )
    timestamps = streamer.timestamps
    eos_ids = model.generation_config.eos_token_id
    eos = {eos_ids} if isinstance(eos_ids, int) else set(eos_ids or ())
    outcome = score(text, work)
    return {
        **outcome,
        "completed": outcome["schema_valid"],
        "eos_stopped": bool(token_ids and token_ids[-1] in eos),
        "tokens": len(token_ids),
        "prompt_tokens": width,
        "text": text,
        "processor_setup_ms": processor_seconds * 1000,
        "elapsed_ms": wall * 1000,
        "first_token_ms": (timestamps[0] - start) * 1000 if timestamps else None,
        "decode_ms_per_token": (
            (timestamps[-1] - timestamps[0]) * 1000 / (len(timestamps) - 1)
            if len(timestamps) > 1
            else None
        ),
        "tokens_per_second": len(token_ids) / wall,
        "processor_ms": None if timed is None else sum(timed.seconds) * 1000,
        "processor_step_ms": None
        if timed is None
        else [v * 1000 for v in timed.seconds],
        "rss_start_bytes": rss[0],
        "rss_sampled_peak_bytes": max(rss),
        "gpu_peak_allocated_bytes": (
            torch.cuda.max_memory_allocated(device)
            if device.startswith("cuda")
            else None
        ),
    }


def brief(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("error") is None:
            groups.setdefault((row["variant"], row["workload"]), []).append(row)
    summary = []
    for (variant, workload), group in groups.items():
        elapsed = sorted(row["elapsed_ms"] for row in group)
        entry = {"variant": variant, "workload": workload, "trials": len(group)}
        for key in (
            "syntax_valid",
            "schema_valid",
            "pydantic_valid",
            "semantic_exact",
            "completed",
            "eos_stopped",
        ):
            entry[key] = sum(row[key] for row in group) / len(group)
        for percentile in (50, 95, 99):
            entry[f"p{percentile}_elapsed_ms"] = elapsed[
                ceil(percentile * len(group) / 100) - 1
            ]
        summary.append(entry)
    return summary


def main() -> None:
    import psutil
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--model-dir", type=Path, required=True)
    cli.add_argument("--revision", default=REVISION)
    cli.add_argument("--device", default="cpu")
    cli.add_argument("--threads", type=int, default=4)
    cli.add_argument("--repeat", type=int, default=3)
    cli.add_argument("--warmup", type=int, default=1)
    cli.add_argument("--max-tokens", type=int, default=16)
    cli.add_argument("--seed", type=int, default=707)
    cli.add_argument("--variants", nargs="+", choices=VARIANTS, default=VARIANTS)
    cli.add_argument("--output", type=Path, default=Path("build/phase7-model"))
    args = cli.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", args.revision):
        cli.error("revision must be a full commit SHA")
    if args.repeat < 1 or args.warmup < 0 or args.max_tokens < 1 or args.threads < 1:
        cli.error("invalid repeat, warmup, thread or token count")
    torch.set_num_threads(args.threads)
    tokenizer = AutoTokenizer.from_pretrained(args.model_dir, local_files_only=True)
    model = (
        AutoModelForCausalLM.from_pretrained(
            args.model_dir,
            local_files_only=True,
            use_safetensors=True,
            torch_dtype=torch.float32,
        )
        .to(args.device)
        .eval()
    )
    eos = model.generation_config.eos_token_id
    adapter = HuggingFaceTokenizerAdapter(
        tokenizer,
        eos_ids=(eos,) if isinstance(eos, int) else eos,
        logits_size=model.config.vocab_size,
    )
    setup = []
    rows: list[dict[str, Any]] = []
    process = psutil.Process()
    cases = workloads()
    for name in args.variants:
        for work in cases:
            print(f"{name}: {work.name}", flush=True)
            start = perf_counter()
            record: dict[str, Any] = {"variant": name, "workload": work.name}
            setup.append(record)
            try:
                factory = prepare(name, work, model, tokenizer, adapter)
            except Exception as error:
                record["error"] = f"{type(error).__name__}: {error}"
                continue
            record["setup_ms"] = (perf_counter() - start) * 1000
            for index in range(-args.warmup, args.repeat):
                try:
                    measured = run_trial(
                        torch,
                        model,
                        tokenizer,
                        factory,
                        work,
                        max_tokens=args.max_tokens,
                        device=args.device,
                        seed=args.seed,
                        process=process,
                    )
                except Exception as error:
                    record["error"] = f"{type(error).__name__}: {error}"
                    rows.append({**record, "trial": index})
                    break
                if index >= 0:
                    rows.append(
                        {
                            "variant": name,
                            "workload": work.name,
                            "trial": index,
                            **measured,
                        }
                    )
    versions = {}
    for name in (
        "torch",
        "transformers",
        "tokenizers",
        "sjn-grammar",
        "outlines",
        "outlines-core",
        "lm-format-enforcer",
        "xgrammar",
        "psutil",
    ):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    report = {
        "metadata": {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "model_revision": args.revision,
            "tokenizer_revision": args.revision,
            "model_config": model.config.model_type,
            "parameters": model.num_parameters(),
            "vocab_size": model.config.vocab_size,
            "os": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "device": args.device,
            "torch_threads": args.threads,
            "seed": args.seed,
            "repeat": args.repeat,
            "warmup": args.warmup,
            "max_new_tokens": args.max_tokens,
            "batch_size": 1,
            "versions": versions,
        },
        "workloads": [
            {
                "name": work.name,
                "schema": work.schema,
                "prompt": work.prompt,
                "expected": work.expected,
            }
            for work in cases
        ],
        "setups": setup,
        "samples": rows,
        "summary": brief(rows),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.with_suffix(".json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    with args.output.with_suffix(".csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        fields = dict.fromkeys(key for row in rows for key in row)
        writer = csv.DictWriter(handle, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} trials to {args.output} (.json/.csv)")


if __name__ == "__main__":
    main()
