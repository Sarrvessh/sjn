"""Reproducible Phase 5 mask ablations and PyTorch transfer measurements."""

import argparse
import csv
import json
import os
import platform
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import metadata
from math import ceil
from pathlib import Path
from random import Random
from sys import getsizeof
from time import perf_counter_ns
from typing import Any

from sjn_grammar import GrammarEngine, MaskCacheConfig, PackedMask, SyntheticTokenizer
from sjn_grammar.constraints.tensor import packed_batch_to_tensor
from sjn_grammar.parsers import EarleyParser
from sjn_grammar.tokenization import Vocabulary

_NO_CACHE = MaskCacheConfig(0, 0, 0, 0)
_TRANSITIONS = MaskCacheConfig(32768, 12 * 1024 * 1024, 0, 0)
_MASKS = MaskCacheConfig(0, 0, 64, 4 * 1024 * 1024)
_COMMON = (
    b'"',
    b"f",
    b"ixed",
    b"file",
    b'"fixed"',
    b" ",
    b"{",
    b"}",
    b"[",
    b"]",
    b",",
    b"1",
    b"2",
    b'{"items":',
    b"\xc3",
    b"\xa9",
    b"\xff",
    b"",
)

Mask = tuple[bool, ...] | PackedMask
Sample = dict[str, str | int]


@dataclass(frozen=True, slots=True)
class Workload:
    name: str
    engine: GrammarEngine
    tokenizer: SyntheticTokenizer
    parsers: tuple[EarleyParser, ...]
    compile_ns: int


def workloads(seed: int) -> list[Workload]:
    rng = Random(seed)
    cases = []
    for name, width, source, prefixes, token_prefix in (
        (
            "sparse_literal",
            4096,
            r's = "\"fixed\"" | "\"file\"";',
            (b"", b'"f', b'"fixed"'),
            b'"key-',
        ),
        (
            "nested_json",
            16384,
            None,
            (b"{", b'{"items":[[1,', b'{"items":[[1,2]]}'),
            b'"other-',
        ),
        (
            "dense_identifier",
            1024,
            "s = [a-z0-9]+;",
            (b"", b"prefix0123", b"prefix01234567890123456789"),
            b"id",
        ),
    ):
        start = perf_counter_ns()
        if source is None:
            engine = GrammarEngine.from_json_schema(
                {
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {"type": "array", "items": {"type": "integer"}},
                        },
                    },
                    "required": ["items"],
                    "additionalProperties": False,
                }
            )
        else:
            engine = GrammarEngine.from_ebnf(source)
        compile_ns = perf_counter_ns() - start
        generated = tuple(
            token_prefix + rng.randbytes(5).hex().encode()
            for _ in range(width - len(_COMMON) - 1)
        )
        tokenizer = SyntheticTokenizer(
            Vocabulary((*_COMMON, *generated, None), frozenset({width - 1}))
        )
        parsers = tuple(engine.new_parser() for _ in prefixes)
        for parser, prefix in zip(parsers, prefixes, strict=True):
            if not parser.advance(prefix):
                raise AssertionError(f"invalid benchmark prefix {prefix!r}")
        cases.append(Workload(name, engine, tokenizer, parsers, compile_ns))
    return cases


def measure_masks(
    workload: Workload, samples: list[Sample], *, repeat: int, warmup: int
) -> list[dict[str, object]]:
    engine, tokenizer, parsers = workload.engine, workload.tokenizer, workload.parsers
    width = len(tokenizer.vocabulary.token_bytes)
    reference = [engine.token_mask(parser, tokenizer) for parser in parsers]
    summaries = []
    for variant, config, packed in (
        ("reference", None, False),
        ("trie_dense", _NO_CACHE, False),
        ("transition_cache_dense", _TRANSITIONS, False),
        ("trie_packed", _NO_CACHE, True),
        ("mask_cache_packed", _MASKS, True),
    ):
        start = perf_counter_ns()
        optimizer = (
            None if config is None else engine.mask_optimizer(tokenizer, cache=config)
        )
        setup = perf_counter_ns() - start
        if optimizer is None:

            def measure(parser: EarleyParser) -> Mask:
                return engine.token_mask(parser, tokenizer)
        elif packed:
            measure = optimizer.packed_mask
        else:
            measure = optimizer.dense_mask
        for run in range(-warmup * len(parsers), repeat * len(parsers)):
            index = run % len(parsers)
            start = perf_counter_ns()
            mask = measure(parsers[index])
            elapsed = perf_counter_ns() - start
            dense = mask.to_bools() if isinstance(mask, PackedMask) else mask
            if dense != reference[index]:
                raise AssertionError(f"{variant} diverged on {workload.name}/{index}")
            if run >= 0:
                object_bytes = getsizeof(mask)
                if isinstance(mask, PackedMask):
                    object_bytes += getsizeof(mask.data)
                samples.append(
                    {
                        "kind": "construction",
                        "workload": workload.name,
                        "variant": variant,
                        "run": run,
                        "prefix_index": index,
                        "vocab_size": width,
                        "batch_size": 1,
                        "elapsed_ns": elapsed,
                        "mask_object_bytes": object_bytes,
                        "allowed": sum(dense),
                    }
                )
        details: dict[str, object] = {
            "workload": workload.name,
            "variant": variant,
            "setup_ns": setup,
            "compile_ns": workload.compile_ns,
        }
        if optimizer is not None:
            details["cache_config"] = asdict(config)
            details["cache_stats"] = asdict(optimizer.cache_stats())
        summaries.append(details)
    return summaries


def measure_tensor(
    samples: list[Sample], *, repeat: int, warmup: int, device: str, seed: int
) -> None:
    import torch

    torch.set_num_threads(1)
    if device.startswith("cuda") and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but PyTorch cannot access it")

    def sync() -> None:
        if device.startswith("cuda"):
            torch.cuda.synchronize(device)

    rng = Random(seed)
    for width in (4096, 16384):
        for batch_size in (1, 8):
            masks = [
                PackedMask.from_ids(width, rng.sample(range(width), width // 16))
                for _ in range(batch_size)
            ]
            dense = [mask.to_bools() for mask in masks]
            expected = torch.tensor(dense, device=device, dtype=torch.bool)
            for variant, fn in _tensor_variants(torch, masks, dense, device):
                for run in range(-warmup, repeat):
                    sync()
                    start = perf_counter_ns()
                    result = fn()
                    sync()
                    elapsed = perf_counter_ns() - start
                    if not torch.equal(result, expected):
                        raise AssertionError(f"{variant} produced a different tensor")
                    if run >= 0:
                        samples.append(
                            {
                                "kind": "tensor",
                                "workload": f"{device}_transfer",
                                "variant": variant,
                                "run": run,
                                "vocab_size": width,
                                "batch_size": batch_size,
                                "elapsed_ns": elapsed,
                            }
                        )


def _tensor_variants(
    torch: Any,
    masks: list[PackedMask],
    dense: list[tuple[bool, ...]],
    device: str,
) -> tuple[tuple[str, Callable[[], Any]], ...]:
    return (
        ("dense_batch", lambda: torch.tensor(dense, device=device, dtype=torch.bool)),
        (
            "packed_per_row",
            lambda: torch.cat(
                [
                    packed_batch_to_tensor((mask,), torch=torch, device=device)
                    for mask in masks
                ]
            ),
        ),
        (
            "packed_batch",
            lambda: packed_batch_to_tensor(masks, torch=torch, device=device),
        ),
    )


def summaries(samples: list[Sample]) -> list[dict[str, object]]:
    groups: dict[tuple[str | int, ...], list[int]] = {}
    keys = ("kind", "workload", "variant", "vocab_size", "batch_size")
    for sample in samples:
        group = tuple(sample[key] for key in keys)
        groups.setdefault(group, []).append(int(sample["elapsed_ns"]))
    result = []
    for key, values in groups.items():
        ordered = sorted(values)
        row: dict[str, object] = dict(zip(keys, key, strict=True))
        for name, percentile in (("p50", 0.50), ("p95", 0.95), ("p99", 0.99)):
            row[f"{name}_ns"] = ordered[ceil(percentile * len(ordered)) - 1]
        row["samples"] = len(values)
        result.append(row)
    return result


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repeat", type=int, default=9)
    cli.add_argument("--warmup", type=int, default=2)
    cli.add_argument("--seed", type=int, default=505)
    cli.add_argument("--device", default="cpu")
    cli.add_argument("--skip-tensor", action="store_true")
    cli.add_argument("--output", type=Path, default=Path("build/phase5-benchmark"))
    args = cli.parse_args()
    if args.repeat <= 0 or args.warmup < 0:
        cli.error("repeat must be positive and warmup must be nonnegative")
    samples: list[Sample] = []
    setups = []
    for workload in workloads(args.seed):
        setups.extend(
            measure_masks(workload, samples, repeat=args.repeat, warmup=args.warmup)
        )
    if not args.skip_tensor:
        measure_tensor(
            samples,
            repeat=args.repeat,
            warmup=args.warmup,
            device=args.device,
            seed=args.seed,
        )
    versions = {}
    for name in ("sjn-grammar", "torch", "transformers", "tokenizers"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    report = {
        "metadata": {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "os": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "device": args.device,
            "torch_threads": 1 if not args.skip_tensor else None,
            "versions": versions,
            "seed": args.seed,
            "repeat": args.repeat,
            "warmup": args.warmup,
            "model_revision": None,
            "tokenizer_revision": None,
        },
        "setups": setups,
        "summary": summaries(samples),
        "samples": samples,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    json_path = args.output.with_suffix(".json")
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    csv_path = args.output.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as output:
        columns = dict.fromkeys(key for row in samples for key in row)
        writer = csv.DictWriter(output, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(samples)
    print(f"Wrote {len(samples)} measurements to {json_path} and {csv_path}")


if __name__ == "__main__":
    main()
