"""Render model benchmark plots from a recorded report."""

import argparse
import json
from pathlib import Path


def main() -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    data = json.loads(args.report.read_text(encoding="utf-8"))
    rows = data["summary"]
    if not rows:
        cli.error("the report has no measured trials")
    cases = list(dict.fromkeys(row["workload"] for row in rows))
    variants = list(dict.fromkeys(row["variant"] for row in rows))
    colors = ["#465e54", "#386e8b", "#2b8864", "#9b6741", "#665397", "#917733"]
    fig, axes = plt.subplots(
        len(cases), 2, figsize=(11, 3.05 * len(cases)), squeeze=False
    )
    for (latency, validity), case in zip(axes, cases, strict=True):
        results = {row["variant"]: row for row in rows if row["workload"] == case}
        labels = [variant for variant in variants if variant in results]
        palette = [colors[variants.index(variant) % len(colors)] for variant in labels]
        latency.barh(
            labels, [results[key]["p50_elapsed_ms"] for key in labels], color=palette
        )
        latency.set_xscale("log")
        latency.set_xlabel("Median generation latency (ms, log scale)")
        latency.set_title(case.replace("_", " ").title(), loc="left")
        validity.barh(
            labels,
            [100 * results[key]["schema_valid"] for key in labels],
            color=palette,
        )
        validity.set_xlim(0, 105)
        validity.set_xlabel("Schema-valid outputs (%)")
        validity.set_title("Independent schema validation", loc="left")
        for axis in (latency, validity):
            axis.invert_yaxis()
            axis.grid(axis="x", alpha=0.18)
            axis.set_axisbelow(True)
            axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(pad=1.45)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=160, facecolor="white")


if __name__ == "__main__":
    main()
