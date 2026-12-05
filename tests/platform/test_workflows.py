"""Exercise workspace workflows using PostgreSQL and signed test identities."""

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

pytest.importorskip("psycopg")
import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from sjn_grammar.server import openrouter
from sjn_platform import security
from sjn_platform.api import app
from sjn_platform.database import connect, migrate
from sjn_platform.worker import run_once

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"enum": ["yes", "no"]}},
    "required": ["answer"],
    "additionalProperties": False,
}


@pytest.fixture
def platform(monkeypatch):
    url = os.getenv("SJN_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set SJN_TEST_DATABASE_URL to a disposable PostgreSQL database")
    monkeypatch.setenv("SJN_DATABASE_URL", url)
    monkeypatch.setenv("SJN_CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("SJN_AUTH_ISSUER", "https://identity.invalid/auth/v1")
    monkeypatch.setenv("SJN_KEY_MODE", "test")
    migrate()
    migrate()
    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(
        security,
        "jwks",
        lambda: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=key.public_key())
        ),
    )

    def headers(**overrides):
        now = datetime.now(UTC)
        claims = {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "role": "authenticated",
            "iss": os.environ["SJN_AUTH_ISSUER"],
            "iat": now,
            "exp": now + timedelta(hours=1),
        }
        return {
            "Authorization": "Bearer "
            + jwt.encode(claims | overrides, key, algorithm="ES256")
        }

    with TestClient(app) as client:
        yield client, headers


def call(client, method, path, status, headers=None, body=None):
    response = client.request(method, "/v1/" + path, headers=headers, json=body)
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json() if response.content else None


def space(client, auth):
    space_id = call(client, "POST", "workspaces", 201, auth, {"name": "Acceptance"})[
        "id"
    ]
    return {**auth, "X-Workspace-ID": space_id}


def test_identity_keys_roles_and_isolation(platform):
    c, sign = platform
    for invalid in [
        sign(aud="other"),
        sign(iss="https://other.invalid"),
        sign(exp=1),
        sign(is_anonymous=True),
        sign(role="service_role"),
        {},
    ]:
        call(c, "GET", "me", 401, invalid)
    owner, outsider = space(c, sign()), space(c, sign())
    viewer = sign()
    person = call(c, "GET", "me", 200, viewer)
    call(c, "PUT", "members", 200, owner, {"user_id": person["id"], "role": "viewer"})
    viewer["X-Workspace-ID"] = owner["X-Workspace-ID"]
    s = call(
        c, "POST", "schemas", 201, owner, {"name": "Answers", "definition": SCHEMA}
    )
    call(c, "GET", "schemas/" + s["id"], 200, viewer)
    call(c, "POST", "schemas/" + s["id"] + "/publish", 403, viewer)
    call(c, "GET", "schemas/" + s["id"], 404, outsider)
    assert not call(c, "GET", "schemas?q=Answers", 200, outsider)
    call(
        c,
        "GET",
        "schemas",
        404,
        {**owner, "X-Workspace-ID": outsider["X-Workspace-ID"]},
    )
    key = call(
        c,
        "POST",
        "api-keys",
        201,
        owner,
        {
            "name": "reader",
            "scopes": ["schemas:read"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    access = {"Authorization": "Bearer " + key["key"]}
    call(c, "GET", "schemas", 200, access)
    call(c, "POST", "schemas/" + s["id"] + "/publish", 403, access)
    call(
        c,
        "GET",
        "schemas",
        404,
        {**access, "X-Workspace-ID": outsider["X-Workspace-ID"]},
    )
    assert key["key"] not in str(call(c, "GET", "api-keys", 200, owner))
    rotated = call(c, "POST", "api-keys/" + key["id"] + "/rotate", 200, owner)
    call(c, "GET", "schemas", 401, access)
    call(c, "DELETE", "api-keys/" + rotated["id"], 204, owner)
    call(c, "GET", "schemas", 401, {"Authorization": "Bearer " + rotated["key"]})


def test_pins_inference_evaluations_and_rollback(platform, monkeypatch):
    c, sign = platform
    owner, other = space(c, sign()), space(c, sign())
    contract = call(
        c, "POST", "schemas", 201, owner, {"name": "Answer", "definition": SCHEMA}
    )
    path = "schemas/" + contract["id"]
    first = call(c, "POST", path + "/publish", 201, owner)
    p = call(
        c,
        "POST",
        "providers",
        201,
        owner,
        {"name": "Test", "model": "test/model", "api_key": "synthetic"},
    )
    assert "synthetic" not in str(call(c, "GET", "providers", 200, owner))
    pin = {"schema_version_id": first["id"], "provider_id": p["id"]}
    dep = call(c, "POST", "deployments", 201, owner, {"name": "Answer", **pin})
    endpoint = "deployments/" + dep["id"]
    calls = []

    def inference(prompt, schema, max_tokens, *, api_key, model):
        assert api_key == "synthetic" and model == "test/model"
        calls.append(prompt)
        if prompt == "invalid":
            return '{"answer":"yes","answer":"no"}'
        return '{"answer":"yes"}'

    monkeypatch.setattr(openrouter, "generate", inference)
    key = call(
        c,
        "POST",
        "api-keys",
        201,
        owner,
        {
            "name": "application",
            "scopes": ["generation:write"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    client_key = {
        "Authorization": "Bearer " + key["key"],
        "Idempotency-Key": str(uuid4()),
    }
    resp = call(c, "POST", endpoint + "/invoke", 200, client_key, {"input": "first"})
    assert resp["status"] == "completed" and resp["data"] == {"answer": "yes"}
    assert (
        resp["schema_version_id"] == first["id"]
        and resp["inference"]["native_token_masking"] is False
    )
    call(c, "POST", endpoint + "/invoke", 409, client_key, {"input": "first"})
    assert calls == ["first"]
    call(c, "POST", endpoint + "/invoke", 404, other, {"input": "secret"})
    assert (
        call(c, "POST", endpoint + "/invoke", 422, owner, {"input": "invalid"})[
            "status"
        ]
        == "validation_failed"
    )
    call(
        c,
        "PATCH",
        path,
        200,
        owner,
        {
            "name": "Answer",
            "definition": {**SCHEMA, "properties": {"answer": {"const": "no"}}},
        },
    )
    second = call(c, "POST", path + "/publish", 201, owner)
    assert (
        call(c, "POST", endpoint + "/invoke", 200, owner, {"input": "still first"})[
            "schema_version_id"
        ]
        == first["id"]
    )
    call(
        c,
        "POST",
        endpoint + "/versions",
        201,
        owner,
        {**pin, "schema_version_id": second["id"]},
    )
    call(c, "POST", endpoint + "/invoke", 422, owner, {"input": "new version"})
    call(c, "POST", endpoint + "/versions/1/activate", 200, owner)
    ds = call(
        c,
        "POST",
        "datasets",
        201,
        owner,
        {
            "name": "Answers",
            "items": [
                {"input": "Compare", "expected": {"answer": "yes"}},
                {"input": "Compare again", "expected": {"answer": "no"}},
            ],
        },
    )
    job = call(
        c,
        "POST",
        "evaluations",
        202,
        owner,
        {"dataset_id": ds["id"], "deployment_id": dep["id"]},
    )
    assert run_once()
    report = call(c, "GET", "evaluations/" + job["id"] + "/results", 200, owner)
    assert [r["exact_match"] for r in report] == [True, False]
    call(c, "GET", "evaluations/" + job["id"] + "/results", 404, other)
    assert call(c, "GET", "evaluations", 200, owner)[0]["exact_matches"] == 1
    assert not call(c, "GET", "usage", 200, other)
    logs = call(c, "GET", "requests", 200, owner)
    assert len(logs) == 6 and "input" not in logs[0] and "data" not in logs[0]
    with connect() as db:
        from psycopg.errors import RaiseException

        with pytest.raises(RaiseException), db.transaction():
            db.execute(
                "UPDATE schema_versions SET definition='{}' WHERE id=%s", (first["id"],)
            )


@pytest.mark.skipif(
    not os.getenv("SJN_QWEN_MODEL_DIR"), reason="Requires local Qwen snapshot"
)
def test_native_worker_round_trip(platform):
    import time
    from concurrent.futures import ThreadPoolExecutor

    pytest.importorskip("torch")
    from sjn_grammar.backends import TransformersBackend
    from sjn_platform.native_worker import infer

    client, sign = platform
    owner = space(client, sign())
    backend = TransformersBackend(
        os.environ["SJN_QWEN_MODEL_DIR"], local_files_only=True
    )
    row = call(client, "POST", "workers", 201, owner, {"name": "CPU", "model": "qwen"})
    worker = {"Authorization": "Bearer " + row["worker_token"]}
    call(client, "POST", "worker/claim", 204, worker)
    draft = call(
        client,
        "POST",
        "schemas",
        201,
        owner,
        {"name": "Confirmation", "format": "ebnf", "definition": 'answer = "yes";'},
    )
    version = call(client, "POST", "schemas/" + draft["id"] + "/publish", 201, owner)
    dep = call(
        client,
        "POST",
        "deployments",
        201,
        owner,
        {
            "name": "CPU confirmation",
            "provider_id": row["id"],
            "schema_version_id": version["id"],
        },
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        reply = pool.submit(
            call,
            client,
            "POST",
            "deployments/" + dep["id"] + "/invoke",
            200,
            owner,
            {"input": "Confirm", "max_output_tokens": 8},
        )
        for _ in range(100):
            lease = client.post("/v1/worker/claim", headers=worker)
            if lease.status_code == 200:
                break
            time.sleep(0.05)
        assert lease.status_code == 200
        job = lease.json()
        measured = infer(job, backend, lambda: False)
        call(
            client,
            "POST",
            "worker/jobs/" + job["id"] + "/finish",
            204,
            worker,
            measured,
        )
        result = reply.result(timeout=10)
    assert result["data"] == "yes" and result["validation"]["grammar_valid"]
    assert (
        result["inference"]["native_token_masking"]
        and result["inference"]["mask_steps"] > 0
    )


def test_invitations_and_provider_credential_lifecycle(platform):
    c, sign = platform
    owner, other = space(c, sign()), space(c, sign())
    body = {"email": "member@example.invalid", "role": "developer"}
    invitation = call(c, "POST", "invitations", 201, owner, body)
    token = {"token": invitation["token"]}
    call(
        c, "POST", "invitations/accept", 404, sign(email="other@example.invalid"), token
    )
    member = sign(email=body["email"])
    accepted = call(c, "POST", "invitations/accept", 200, member, token)
    assert accepted["workspace_id"] == owner["X-Workspace-ID"]
    call(c, "POST", "invitations/accept", 404, member, token)
    provider = call(
        c,
        "POST",
        "providers",
        201,
        owner,
        {"name": "synthetic", "model": "test/model", "api_key": "initial"},
    )
    path = "providers/" + provider["id"]
    call(c, "PUT", path + "/credential", 404, other, {"api_key": "different"})
    call(c, "PUT", path + "/credential", 204, owner, {"api_key": "rotated"})
    with connect() as db:
        sealed = db.execute(
            "SELECT encrypted_key FROM providers WHERE id=%s", (provider["id"],)
        ).fetchone()["encrypted_key"]
        assert security.secret_box().decrypt(sealed) == b"rotated"
    call(c, "DELETE", path, 204, owner)
    assert not call(c, "GET", "providers", 200, owner)
