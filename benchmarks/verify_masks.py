"""Count false allows and false rejects against the exhaustive vocabulary scanner."""

import argparse
import csv
import json
from pathlib import Path

from mask_benchmark import workloads

from sjn_grammar import MaskCacheConfig


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seed", type=int, default=505)
    cli.add_argument("--output", type=Path, default=Path("build/phase7-mask-audit"))
    args = cli.parse_args()
    rows = []
    for workload in workloads(args.seed):
        parsers = workload.parsers
        baseline = [
            workload.engine.token_mask(parser, workload.tokenizer) for parser in parsers
        ]
        for name, config in (
            ("trie", MaskCacheConfig(0, 0, 0, 0)),
            ("transition_cache", MaskCacheConfig(mask_entries=0)),
            ("mask_cache", MaskCacheConfig()),
        ):
            optimized = workload.engine.mask_optimizer(workload.tokenizer, cache=config)
            comparisons = zip(parsers, baseline, strict=True)
            for index, (parser, truth) in enumerate(comparisons):
                optimized.packed_mask(parser)
                predicted = optimized.packed_mask(parser.clone()).to_bools()
                pairs = list(zip(truth, predicted, strict=True))
                false_allow = sum(not actual and selected for actual, selected in pairs)
                false_reject = sum(
                    actual and not selected for actual, selected in pairs
                )
                valid = sum(truth)
                invalid = len(truth) - valid
                rows.append({
                    "workload": workload.name, "variant": name, "prefix": index,
                    "valid_ids": valid, "invalid_ids": invalid,
                    "false_allows": false_allow, "false_rejects": false_reject,
                    "false_allow_rate": false_allow / invalid if invalid else None,
                    "false_reject_rate": false_reject / valid if valid else None,
                })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.with_suffix(".json").write_text(
        json.dumps({"seed": args.seed, "samples": rows}, indent=2) + "\n",
        encoding="utf-8",
    )
    csv_path = args.output.with_suffix(".csv")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    decisions = sum(row["valid_ids"] + row["invalid_ids"] for row in rows)
    false = sum(row["false_allows"] + row["false_rejects"] for row in rows)
    print(f"{decisions} decisions across {len(rows)} masks; {false} discrepancies")
    if false:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
