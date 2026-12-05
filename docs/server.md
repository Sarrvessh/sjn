# Local HTTP API and observability

Install the optional server dependencies and run the deterministic demo. By default the server binds to loopback.

```shell
python -m pip install -e ".[server]"
python -m sjn_grammar.server --demo
```

Use `python -m pip install -e ".[server,transformers]"` for a local model. The model is loaded before the listener starts, and the request body can select only a registered model ID.

```shell
python -m sjn_grammar.server --model build/phase3-qwen-model --model-id qwen --local-files-only --optimized-masks
```

The Python factory `sjn_grammar.server.create_app(models, config=..., observer=...)` accepts a mapping of model IDs to backends. The grammar SDK and mock backend work without the server extras.

## Endpoints

| Route | Input and result |
| --- | --- |
| `GET /health` | Reports that the server is responsive and counts registered models. |
| `GET /v1/models` | Lists registered model IDs using the OpenAI list envelope. |
| `POST /v1/grammar/compile` | Accepts `grammar` or `json_schema`. Returns the start rule, production count, and any schema capabilities. |
| `POST /v1/grammar/validate` | Accepts the same source plus `text`. Returns grammar and schema validity and structured issues. |
| `POST /v1/generate` | Accepts a source, prompt, model, and generation options. Returns text, parsed JSON where applicable, validation, and token timings. |
| `POST /v1/chat/completions` | Accepts a constrained, text-only chat request. Returns a single assistant choice or completion chunks. |
| `GET /metrics` | Renders the app's Prometheus registry when enabled. |

Grammar and schema are mutually exclusive. An explicit `start` applies to EBNF. Compilation is per request, with no grammar ID registry. A single configured model is used when `model` is omitted. Sampling fields include `temperature`, `top_k`, `top_p`, and `seed`. Native generation accepts `max_new_tokens` and `stream`.

```json
{
  "model": "local",
  "grammar": "answer = \"yes\" | \"no\";",
  "prompt": "Answer with yes or no.",
  "max_new_tokens": 8,
  "stream": false
}
```

PowerShell example.

```powershell
$body = @{
    model = 'local'
    grammar = 'answer = "yes" | "no";'
    prompt = 'Answer with yes or no.'
} | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/v1/generate -Method Post -ContentType application/json -Body $body
```

Linux or WSL2 example.

```bash
curl -s http://127.0.0.1:8000/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"model":"local","grammar":"answer = \"yes\" | \"no\";","prompt":"Answer with yes or no."}'
```

## Streaming and compatibility

With `stream: true`, the native route emits named SSE `token` events and one terminal `result` or `error` event. A token containing part of a UTF-8 scalar can have an empty text delta. A successful terminal result establishes that the entire output satisfies the grammar. Non-streaming errors use an HTTP error status and a JSON error object. Streaming errors are emitted after the SSE headers, so the HTTP status remains 200 for those responses. [FastAPI streaming response documentation](https://fastapi.tiangolo.com/advanced/custom-response/)

The chat route accepts system, user, and assistant messages containing strings. It renders these as a plain role-prefixed transcript and adds an assistant cue. Supply `response_format.type: "json_schema"` with a named `json_schema.schema`, or use the SJN `grammar` extension. Either `max_tokens` or `max_completion_tokens` sets the chat budget. Chat streams use data-only completion chunks followed by `[DONE]`. Successful chat completions include one choice. Tool execution, multimodal content, multiple choices, usage counters, and the rest of the OpenAI API are outside this subset. A grammar-incomplete budget stop is an error. A budget stop with accepted output can return the finish reason `length`.

## Admission and cancellation

The default configuration admits one model or grammar worker at a time. It caps request bodies at 128 KiB, grammar and serialized schema input at 32 KiB, prompts at 16 KiB, and generation at 256 tokens. Configurable parser limits apply inside the worker. The default deadline is 60 seconds from route entry, including body consumption and generation. Oversized bodies are rejected during reads. Saturation returns 429 without waiting for a slot.

Streaming uses a bounded 16-event buffer by default. The ASGI loop monitors disconnects while a separate worker holds the model session. Disconnects and timeouts request cooperative cancellation. A synchronous model forward, parser operation, or backend cleanup can run until it returns. Such work keeps its slot until the worker exits. Deadlines return HTTP 504 or a terminal SSE error. Concurrent jobs have separate parsers, model sessions, and any request-scoped mask caches. This is a local single-process server with no built-in authentication.

## Runtime observability

An optional SDK observer receives operation name, outcome, start time, and elapsed seconds for compilation, committed parser transitions, masking, full-mask cache lookups, model forwards, sampling, final validation, and generation. Pass it to the engine or app factory. Exporters omit prompt text, output, token IDs, grammar contents, and exception messages. Prometheus exposes `sjn_operations_total` and `sjn_operation_duration_seconds`. The optional OpenTelemetry adapter creates a span per operation, using an application's configured tracer provider and exporter. [Prometheus client instrumentation](https://prometheus.github.io/client_python/instrumenting/) · [OpenTelemetry Python instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/)

```python
from sjn_grammar.server import create_app
from sjn_grammar.telemetry.opentelemetry import OpenTelemetryObserver

# Configure an SDK provider and exporter before creating the observer.
app = create_app({}, observer=OpenTelemetryObserver())
```

Install `.[telemetry]` for the OpenTelemetry API and use a configured SDK and exporter to collect spans. Install `.[dev,server]` plus HTTPX and the OpenTelemetry SDK to run all production-interface tests.

```shell
python -m pip install -e ".[dev,server,telemetry]" httpx opentelemetry-sdk
python -m pytest tests/integration/test_server.py tests/unit/test_observability.py
```
