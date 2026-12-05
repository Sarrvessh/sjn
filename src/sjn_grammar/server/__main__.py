"""Start a local SJN Grammar server with a model or a deterministic demo."""

import argparse
import os
from importlib import import_module
from pathlib import Path

from sjn_grammar import SyntheticTokenizer, Vocabulary
from sjn_grammar.backends import MockBackend, TransformersBackend
from sjn_grammar.contracts import Backend
from sjn_grammar.server import ServerConfig, create_app


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument(
        "--openrouter", action="store_true", help="Hosted OpenRouter workspace"
    )
    source.add_argument("--model", help="Transformers model ID or local directory")
    cli.add_argument("--model-id", default="local", help="API-visible model identifier")
    cli.add_argument("--revision")
    cli.add_argument("--device", default="cpu")
    cli.add_argument("--local-files-only", action="store_true")
    cli.add_argument("--host", default="127.0.0.1")
    cli.add_argument("--port", type=int, default=8000)
    cli.add_argument("--timeout", type=float, default=60.0)
    cli.add_argument("--max-concurrency", type=int, default=1)
    cli.add_argument("--optimized-masks", action="store_true")
    cli.add_argument("--playground", action="store_true")
    cli.add_argument(
        "--env-file", default=".env", help="Environment file (default: .env)"
    )
    args = cli.parse_args()
    if args.env_file and Path(args.env_file).is_file():
        for line in Path(args.env_file).read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                name = name.strip()
                if name in {"OPENROUTER_API_KEY", "SJN_ACCESS_PASSWORD"}:
                    os.environ.setdefault(name, value.strip().strip("\"'"))
    if args.openrouter and not os.environ.get("OPENROUTER_API_KEY"):
        cli.error("Set OPENROUTER_API_KEY or pass --env-file .env")
    if args.openrouter and not os.environ.get("SJN_ACCESS_PASSWORD"):
        cli.error("Set SJN_ACCESS_PASSWORD in the environment file before public use")

    config = ServerConfig(
        timeout_seconds=args.timeout,
        max_concurrency=args.max_concurrency,
        optimized_masks=args.optimized_masks,
        playground=args.playground or args.openrouter,
        access_password=os.environ.get("SJN_ACCESS_PASSWORD") or None,
    )
    backend: Backend
    if args.openrouter:
        app = create_app({}, config=config)
        uvicorn = import_module("uvicorn")
        uvicorn.run(app, host=args.host, port=args.port, access_log=False)
        return
    if args.demo:
        backend = demo_backend()
    else:
        backend = TransformersBackend(
            args.model,
            device=args.device,
            revision=args.revision,
            local_files_only=args.local_files_only,
        )
    app = create_app({args.model_id: backend}, config=config)
    uvicorn = import_module("uvicorn")
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)


def demo_backend() -> MockBackend:
    vocabulary = Vocabulary(
        (b"yes", b"no", b'"yes"', b'"no"', b"maybe", None), frozenset({5})
    )
    return MockBackend(
        SyntheticTokenizer(vocabulary),
        lambda _prompt, generated: (2, 1, 2, 1, 10, 20 if generated else 5),
    )


if __name__ == "__main__":
    main()
