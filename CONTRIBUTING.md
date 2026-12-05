# Contributing

Use Python 3.11 or newer. The runtime SDK has no mandatory dependencies. Install the development and server tooling to run the entire model-free suite.

```shell
python -m pip install -e ".[dev,server,telemetry]" httpx opentelemetry-sdk
python -m ruff check .
python -m mypy src/sjn_grammar
python -m pytest
python -m build
python -m twine check dist/*
```

Install Twine separately for distribution metadata checks. A model download is optional. The [model integration guide](docs/model-integration.md) contains pinned offline verification instructions.

- Preserve the exhaustive mask implementation as a correctness oracle. Compare any optimized path to it on split UTF-8, EOS, and resource-limit cases.
- Keep JSON Schema support explicit. When adding a constraint, document the enforced profile and include a positive and negative validation case.
- Report benchmark versions, workloads, and raw samples together. Distinguish grammar validity, semantic correctness, and measured runtime.
- Keep optional inference, API, and benchmark dependencies out of the runtime import path.

Use [the security policy](SECURITY.md) for private reports involving resource exhaustion, sensitive data, or other security impact.
