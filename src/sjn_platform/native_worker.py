"""Run the native data plane next to a verified local model snapshot."""

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from sjn_client import SJN
from sjn_grammar import GenerationOptions, GrammarEngine
from sjn_grammar.backends import TransformersBackend


def infer(job, backend, cancelled):
    if job["format"] == "ebnf":
        engine = GrammarEngine.from_ebnf(job["definition"])
    else:
        engine = GrammarEngine.from_json_schema(json.loads(job["definition"]))
    result = engine.generate(
        backend=backend,
        prompt=job["prompt"],
        options=GenerationOptions(max_new_tokens=job["max_tokens"]),
        optimizer=engine.mask_optimizer(backend.tokenizer),
        cancel=cancelled,
    )
    return {
        "status": result.status.value,
        "text": result.text,
        "output_tokens": len(result.token_ids),
        "mask_steps": len(result.metrics),
    }


def main():
    client = SJN(os.environ["SJN_API_URL"], os.environ["SJN_WORKER_TOKEN"])
    backend = TransformersBackend(
        os.environ["SJN_MODEL_DIR"],
        local_files_only=True,
        device=os.getenv("SJN_DEVICE", "cpu"),
    )

    def send(path, body=None):
        req = Request(
            client.base_url + "/v1/worker/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": "Bearer " + os.environ["SJN_WORKER_TOKEN"],
                "Content-Type": "application/json",
            },
        )
        with client._opener.open(req, timeout=6) as res:
            return None if res.status == 204 else json.load(res)

    while True:
        try:
            job = send("claim", {})
            if job is None:
                time.sleep(1)
                continue
            deadline = time.monotonic() + 54
            last_check = 0.0

            def cancelled():
                nonlocal last_check
                now = time.monotonic()
                if now >= deadline:
                    return True
                if now - last_check > 1:
                    last_check = now
                    try:
                        send("jobs/" + job["id"] + "/active")
                    except (URLError, TimeoutError):
                        return True
                return False

            if job["model"] != os.environ["SJN_MODEL_ID"]:
                result = {
                    "status": "model_mismatch",
                    "text": "",
                    "output_tokens": 0,
                    "mask_steps": 0,
                }
            else:
                try:
                    result = infer(job, backend, cancelled)
                except Exception:
                    result = {
                        "status": "worker_error",
                        "text": "",
                        "output_tokens": 0,
                        "mask_steps": 0,
                    }
            send("jobs/" + job["id"] + "/finish", result)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise SystemExit("Worker credentials rejected") from None
            time.sleep(2)
        except (URLError, TimeoutError):
            time.sleep(2)


if __name__ == "__main__":
    main()
