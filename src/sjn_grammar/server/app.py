"""FastAPI routes and admission for the local SJN Grammar API."""

import hashlib
import hmac
from collections.abc import AsyncGenerator, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from secrets import compare_digest
from time import monotonic, perf_counter
from urllib.parse import parse_qs

from fastapi import FastAPI, Request, Response
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from sjn_grammar import (
    Backend,
    GenerationOptions,
    GenerationResult,
    GrammarEngine,
    GrammarError,
    MaskCacheConfig,
    ResourceLimitError,
    SchemaCompilationError,
)
from sjn_grammar.server.config import ServerConfig
from sjn_grammar.server.errors import APIError
from sjn_grammar.server.jobs import Job, WorkerPool
from sjn_grammar.server.login import login_page
from sjn_grammar.server.openrouter import canonicalize
from sjn_grammar.server.openrouter import generate as openrouter_generate
from sjn_grammar.server.playground import asset, compare
from sjn_grammar.server.requests import (
    ChatRequest,
    GenerateRequest,
    GrammarRequest,
    SamplingRequest,
    ValidateRequest,
    read_request,
)
from sjn_grammar.server.responses import (
    ChatResponse,
    dumps,
    json_response,
    native_result,
    require_success,
    sse,
)
from sjn_grammar.server.streaming import EventStream
from sjn_grammar.telemetry import Observer, OperationEvent
from sjn_grammar.telemetry.prometheus import PrometheusObserver


@dataclass(frozen=True, slots=True)
class _GrammarInput:
    grammar: str | None
    schema: dict[str, object] | None
    start: str | None

    @classmethod
    def from_request(cls, request: GrammarRequest) -> "_GrammarInput":
        return cls(request.grammar, request.json_schema, request.start)


@dataclass(frozen=True, slots=True)
class _Generation:
    model: str
    backend: Backend
    source: _GrammarInput
    prompt: str
    options: GenerationOptions
    stream: bool

    def finish_reason(self, result: GenerationResult) -> str:
        eos = self.backend.tokenizer.vocabulary.eos_ids
        return (
            "stop"
            if result.metrics and result.metrics[-1].token_id in eos
            else "length"
        )


class _Service:
    def __init__(
        self,
        models: Mapping[str, Backend],
        config: ServerConfig,
        observer: Observer | None,
    ) -> None:
        self.models = dict(models)
        self.config = config
        self.pool = WorkerPool(config.max_concurrency, config.stream_buffer)
        self.metrics = PrometheusObserver() if config.prometheus else None
        observers = tuple(item for item in (self.metrics, observer) if item is not None)

        def dispatch(event: OperationEvent) -> None:
            for item in observers:
                item(event)

        self.observer = dispatch if observers else None

    def deadline(self) -> float:
        return monotonic() + self.config.timeout_seconds

    def compile(self, source: _GrammarInput) -> GrammarEngine:
        if (source.grammar is None) == (source.schema is None):
            raise APIError(
                422, "grammar_required", "Provide exactly one grammar or schema."
            )
        try:
            if source.grammar is not None:
                _check_size(source.grammar, self.config.max_schema_bytes, "grammar")
                return GrammarEngine.from_ebnf(
                    source.grammar,
                    start=source.start,
                    limits=self.config.grammar_limits,
                    observer=self.observer,
                )
            if source.start is not None:
                raise APIError(
                    422, "invalid_start", "Start is only available for EBNF."
                )
            assert source.schema is not None
            _check_size(dumps(source.schema), self.config.max_schema_bytes, "schema")
            return GrammarEngine.from_json_schema(
                source.schema, limits=self.config.grammar_limits, observer=self.observer
            )
        except GrammarError as error:
            raise APIError(
                422,
                "invalid_grammar",
                str(error),
                details={"line": error.line, "column": error.column},
            ) from error
        except SchemaCompilationError as error:
            raise APIError(
                422, "invalid_schema", str(error), details={"pointer": error.pointer}
            ) from error
        except (ResourceLimitError, RecursionError) as error:
            if isinstance(error, RecursionError):
                raise APIError(
                    422, "resource_limit", "Schema nesting exceeds its limit."
                ) from error
            raise APIError(422, "resource_limit", str(error)) from error
        except ValueError as error:
            raise APIError(
                422, "invalid_schema", "Invalid JSON schema values."
            ) from error

    def generation(
        self,
        request: SamplingRequest,
        source: _GrammarInput,
        prompt: str,
        max_tokens: int | None,
        *,
        diagnostics: bool = False,
    ) -> _Generation:
        if diagnostics and not self.config.playground:
            raise APIError(
                403, "diagnostics_disabled", "Playground diagnostics are disabled."
            )
        model = request.model
        if model is None and len(self.models) == 1:
            model = next(iter(self.models))
        if model is None:
            raise APIError(422, "model_required", "Specify a registered model ID.")
        backend = self.models.get(model)
        if backend is None:
            raise APIError(
                404, "model_not_found", "The requested model is not registered."
            )
        _check_size(prompt, self.config.max_prompt_bytes, "prompt")
        if max_tokens is not None and max_tokens > self.config.max_new_tokens:
            raise APIError(
                422, "max_tokens", "Requested token count exceeds the limit."
            )
        options = GenerationOptions(
            max_new_tokens=self.config.max_new_tokens
            if max_tokens is None
            else max_tokens,
            temperature=request.temperature,
            top_k=request.top_k,
            top_p=request.top_p,
            seed=request.seed,
            diagnostics=diagnostics,
        )
        return _Generation(model, backend, source, prompt, options, request.stream)

    def run(self, request: _Generation, job: Job[GenerationResult]) -> GenerationResult:
        engine = self.compile(request.source)
        optimizer = None
        if self.config.optimized_masks and not job.cancelled():
            # HTTP requests supply their own grammar. Keep caches request scoped.
            optimizer = engine.mask_optimizer(
                request.backend.tokenizer, cache=MaskCacheConfig()
            )
        with closing(
            engine.stream(
                backend=request.backend,
                prompt=request.prompt,
                options=request.options,
                cancel=job.cancelled,
                optimizer=optimizer,
                observer=self.observer,
            )
        ) as events:
            for event in events:
                if isinstance(event, GenerationResult):
                    return event
                if request.stream and not job.publish(event):
                    break
        raise APIError(499, "cancelled", "Generation was cancelled.")


def _check_size(value: str, maximum: int, field: str) -> None:
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise APIError(
            422, "invalid_unicode", f"Invalid Unicode in {field}."
        ) from error
    if size > maximum:
        raise APIError(
            413, f"{field}_too_large", f"The {field} exceeds its byte limit."
        )


class _PreviewAccess:
    def __init__(self, app: ASGIApp, password: str) -> None:
        self.app = app
        self.expected = hmac.new(password.encode(), b"sjn-session", hashlib.sha256)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not path.startswith(("/playground/", "/v1/"))
            or path == "/playground/login"
        ):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        cookie = request.cookies.get("sjn_access", "").encode()
        if compare_digest(cookie, self.expected.hexdigest().encode()):
            await self.app(scope, receive, send)
            return
        if path == "/playground/" and request.method == "GET":
            response = login_page()
        else:
            response = json_response(
                {
                    "error": {
                        "code": "unauthorized",
                        "message": "Enter the workspace password.",
                    }
                },
                401,
            )
        await response(scope, receive, send)


def build_app(
    models: Mapping[str, Backend], config: ServerConfig, observer: Observer | None
) -> FastAPI:
    service = _Service(models, config, observer)
    app = FastAPI(title="SJN Grammar")

    if config.playground and config.access_password:
        app.add_middleware(_PreviewAccess, password=config.access_password)

    @app.get("/playground/login", include_in_schema=False)
    async def sign_in() -> Response:
        return login_page()

    @app.post("/playground/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 4096:
                raise APIError(413, "login_size", "Login request too large.")
        form = parse_qs(raw.decode("utf-8", errors="replace"))
        supplied = form.get("password", [""])[0]
        password = config.access_password
        if not password or not compare_digest(supplied.encode(), password.encode()):
            return login_page(error=True)
        response = Response(status_code=303, headers={"Location": "/playground/"})
        response.set_cookie(
            "sjn_access",
            hmac.new(password.encode(), b"sjn-session", hashlib.sha256).hexdigest(),
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(APIError)
    async def handle_api(_request: Request, error: APIError) -> Response:
        return json_response(error.payload(), error.status)

    @app.exception_handler(HTTPException)
    async def handle_http(_request: Request, error: HTTPException) -> Response:
        failure = APIError(error.status_code, "http_error", str(error.detail))
        response = json_response(failure.payload(), error.status_code)
        if error.headers:
            response.headers.update(error.headers)
        return response

    @app.get("/health")
    async def health() -> Response:
        return json_response({"status": "ok", "models": len(service.models)})

    @app.get("/v1/models")
    async def list_models() -> Response:
        return json_response(
            {
                "object": "list",
                "data": [
                    {"id": name, "object": "model", "created": 0, "owned_by": "local"}
                    for name in service.models
                ],
            }
        )

    @app.get("/metrics")
    async def metrics() -> Response:
        if service.metrics is None:
            raise APIError(404, "metrics_disabled", "Metrics are disabled.")
        payload, media_type = service.metrics.render()
        return Response(payload, headers={"content-type": media_type})

    @app.post("/v1/grammar/compile")
    async def compile_grammar(request: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            request, GrammarRequest, max_bytes=config.max_body_bytes, deadline=deadline
        )

        def compile_request(_job: Job[dict[str, object]]) -> dict[str, object]:
            start = perf_counter()
            engine = service.compile(_GrammarInput.from_request(body))
            elapsed = perf_counter() - start
            capabilities = engine.capabilities
            return {
                "status": "compiled",
                "start": engine.grammar.names[engine.grammar.start],
                "productions": len(engine.grammar.productions),
                "compile_seconds": elapsed,
                "capabilities": None if capabilities is None else asdict(capabilities),
            }

        job = service.pool.submit(deadline, compile_request)
        return json_response(await job.result(request.is_disconnected))

    @app.post("/v1/grammar/validate")
    async def validate_grammar(request: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            request, ValidateRequest, max_bytes=config.max_body_bytes, deadline=deadline
        )
        _check_size(body.text, config.grammar_limits.max_input_bytes, "text")

        def validate_request(_job: Job[dict[str, object]]) -> dict[str, object]:
            engine = service.compile(_GrammarInput.from_request(body))
            try:
                return asdict(engine.validate(body.text, observer=service.observer))
            except ResourceLimitError as error:
                raise APIError(422, "resource_limit", str(error)) from error

        job = service.pool.submit(deadline, validate_request)
        return json_response(await job.result(request.is_disconnected))

    @app.post("/v1/generate")
    async def generate(request: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            request, GenerateRequest, max_bytes=config.max_body_bytes, deadline=deadline
        )
        options = service.generation(
            body,
            _GrammarInput.from_request(body),
            body.prompt,
            body.max_new_tokens,
            diagnostics=body.diagnostics,
        )
        return await _generate_response(service, request, options, deadline)

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            request, ChatRequest, max_bytes=config.max_body_bytes, deadline=deadline
        )
        if body.max_tokens is not None and body.max_completion_tokens is not None:
            raise APIError(422, "max_tokens", "Specify just one chat token budget.")
        maximum = body.max_completion_tokens
        if maximum is None:
            maximum = body.max_tokens
        schema = (
            None if body.response_format is None else body.response_format.json_schema
        )
        source = _GrammarInput(
            body.grammar, None if schema is None else schema.definition, None
        )
        prompt = "\n".join(f"{item.role}: {item.content}" for item in body.messages)
        options = service.generation(body, source, prompt + "\nassistant:", maximum)
        return await _generate_response(
            service, request, options, deadline, ChatResponse.new(options.model)
        )

    if config.playground:
        _mount_playground(app, service)
    return app


def _mount_playground(app: FastAPI, service: _Service) -> None:
    @app.post("/playground/openrouter", include_in_schema=False)
    async def hosted(http: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            http,
            GenerateRequest,
            max_bytes=service.config.max_body_bytes,
            deadline=deadline,
        )
        if body.json_schema is None or body.grammar is not None:
            raise APIError(422, "schema_required", "OpenRouter requires a JSON Schema.")
        schema = body.json_schema
        _check_size(body.prompt, service.config.max_prompt_bytes, "prompt")
        maximum = body.max_new_tokens if body.max_new_tokens is not None else 256
        if maximum < 1 or maximum > service.config.max_new_tokens:
            raise APIError(
                422, "max_tokens", "Requested token count exceeds the limit."
            )

        def run(_job: Job[dict[str, object]]) -> dict[str, object]:
            engine = service.compile(_GrammarInput.from_request(body))
            text = openrouter_generate(body.prompt, schema, maximum)
            try:
                normalized = canonicalize(text, schema)
            except (ValueError, TypeError):
                raise APIError(
                    502, "invalid_json", "OpenRouter returned invalid JSON."
                ) from None
            validation = engine.validate(normalized)
            return {
                "text": text,
                "validation": asdict(validation),
                "model": "stealth/tinsel-alpha",
            }

        return json_response(
            await service.pool.submit(deadline, run).result(http.is_disconnected)
        )

    @app.get("/playground/", include_in_schema=False)
    async def playground() -> Response:
        return asset("index.html")

    @app.get("/playground/assets/{name}", include_in_schema=False)
    async def playground_asset(name: str) -> Response:
        return asset(name) if name != "index.html" else asset("")

    @app.post("/playground/compare", include_in_schema=False)
    async def playground_compare(http: Request) -> Response:
        deadline = service.deadline()
        body = await read_request(
            http,
            GenerateRequest,
            max_bytes=service.config.max_body_bytes,
            deadline=deadline,
        )
        options = service.generation(
            body, _GrammarInput.from_request(body), body.prompt, body.max_new_tokens
        )

        def run(job: Job[dict[str, object]]) -> dict[str, object]:
            engine = service.compile(options.source)
            return compare(
                engine, options.backend, options.prompt, options.options, job.cancelled
            )

        return json_response(
            await service.pool.submit(deadline, run).result(http.is_disconnected)
        )


async def _generate_response(
    service: _Service,
    http: Request,
    request: _Generation,
    deadline: float,
    chat: ChatResponse | None = None,
) -> Response:
    job = service.pool.submit(deadline, lambda worker: service.run(request, worker))
    if request.stream:
        return EventStream(_stream(job, request, chat), job.cancel)
    result = await job.result(http.is_disconnected)
    require_success(result)
    if chat is None:
        return json_response(native_result(result))
    return json_response(chat.completion(result, request.finish_reason(result)))


async def _stream(
    job: Job[GenerationResult], request: _Generation, chat: ChatResponse | None
) -> AsyncGenerator[str, None]:
    try:
        if chat is not None:
            yield sse(chat.chunk({"role": "assistant"}))
        async for event in job.tokens():
            if chat is None:
                yield sse(asdict(event), event="token")
            elif event.text_delta:
                yield sse(chat.chunk({"content": event.text_delta}))
        result = await job.result()
        require_success(result)
        if chat is None:
            yield sse(native_result(result), event="result")
        else:
            yield sse(chat.chunk({}, finish_reason=request.finish_reason(result)))
    except APIError as error:
        yield sse(error.payload(), event="error" if chat is None else None)
    finally:
        job.cancel()
    if chat is not None:
        yield "data: [DONE]\n\n"
