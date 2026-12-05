# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Engineers learning or debugging grammar-constrained inference on local hardware. The playground supports the project author's milestone-based learning workflow.

## Product Purpose

Expose how an incremental grammar and model vocabulary constrain each generated token. Show the actual parser state, candidate decisions, and output validation for a local model run.

## Operating Context

The optional FastAPI server hosts the playground. Model access stays on the local server. The repository prioritizes a dependency-light Python runtime, CPU verification, and reproducible measurements.

## Capabilities and Constraints

The surface must edit prompts and constraint sources, select a registered model, stream output, inspect token decisions, and compare constrained and unconstrained runs. The existing specification delegates a lightweight frontend framework choice.

## Accessibility & Inclusion

Keep editors usable with a keyboard. Distinguish statuses with text as well as color. Preserve the same task order on narrow screens.
