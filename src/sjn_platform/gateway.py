"""Pinned deployment invocation with workspace accounting and admission control."""

import json
from time import monotonic
from typing import Annotated
from uuid import UUID

import simplejson
from fastapi import APIRouter, Depends, Header, HTTPException, Response

from sjn_grammar.server import openrouter
from sjn_grammar.server.errors import APIError

from . import compatible
from .contracts import (
    DeploymentInput,
    Invoke,
    NewCredential,
    Offset,
    Page,
    ProviderInput,
    Revision,
)
from .database import audit, connect, one
from .native import dispatch
from .registry import compile_contract
from .security import Access, permit, secret_box

router = APIRouter()


@router.put("/v1/providers/{provider_id}/credential", status_code=204)
def rotate_provider(
    provider_id: UUID,
    body: NewCredential,
    ctx: Access = Depends(permit("providers:write")),
):
    sealed = secret_box().encrypt(body.api_key.get_secret_value().encode())
    with connect() as db:
        one(
            db.execute(
                """UPDATE providers SET encrypted_key=%s
            WHERE workspace_id=%s AND id=%s AND backend<>'native' AND NOT disabled
            RETURNING id""",
                (sealed, ctx.workspace, provider_id),
            )
        )
        audit(db, ctx, "provider.credential_rotated", provider_id)


@router.delete("/v1/providers/{provider_id}", status_code=204)
def disable_provider(
    provider_id: UUID, ctx: Access = Depends(permit("providers:write"))
):
    with connect() as db:
        one(
            db.execute(
                """UPDATE providers SET disabled=true, encrypted_key=NULL
            WHERE workspace_id=%s AND id=%s AND backend<>'native' RETURNING id""",
                (ctx.workspace, provider_id),
            )
        )
        audit(db, ctx, "provider.disabled", provider_id)


@router.post("/v1/providers", status_code=201)
def provider(body: ProviderInput, ctx: Access = Depends(permit("providers:write"))):
    if body.backend == "compatible":
        compatible.endpoint(body.endpoint_name, ctx.workspace)
    elif body.endpoint_name:
        raise HTTPException(422, "OpenRouter uses a fixed endpoint")
    encrypted = secret_box().encrypt(body.api_key.get_secret_value().encode())
    with connect() as db:
        row = one(
            db.execute(
                """
                    INSERT INTO
                    providers(workspace_id,name,model,encrypted_key,backend,endpoint_name)
                    VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,name,model,backend
                    """,
                (
                    ctx.workspace,
                    body.name,
                    body.model,
                    encrypted,
                    body.backend,
                    body.endpoint_name,
                ),
            )
        )
        audit(db, ctx, "provider.created", row["id"])
        return row


@router.get("/v1/providers")
def providers(
    limit: Page = 50,
    offset: Offset = 0,
    ctx: Access = Depends(permit("providers:read")),
):
    with connect() as db:
        return db.execute(
            """
                SELECT id,name,model,backend FROM providers WHERE workspace_id=%s
                AND NOT disabled ORDER BY created_at,id LIMIT %s OFFSET %s
                """,
            (ctx.workspace, limit, offset),
        ).fetchall()


def pin(db, ctx, deployment_id, revision, body):
    row = one(
        db.execute(
            """SELECT s.format,s.definition,p.backend FROM schema_versions s
        JOIN providers p ON s.workspace_id=p.workspace_id WHERE s.workspace_id=%s
        AND s.id=%s AND p.id=%s AND NOT p.disabled""",
            (ctx.workspace, body.schema_version_id, body.provider_id),
        )
    )
    if row["backend"] != "native" and (
        row["format"] != "json_schema"
        or json.loads(row["definition"]).get("type") != "object"
    ):
        raise HTTPException(
            422, "OpenRouter deployments require a root object JSON Schema"
        )
    db.execute(
        """INSERT INTO deployment_versions
        (workspace_id,deployment_id,revision,schema_version_id,provider_id)
        VALUES (%s,%s,%s,%s,%s)""",
        (
            ctx.workspace,
            deployment_id,
            revision,
            body.schema_version_id,
            body.provider_id,
        ),
    )
    audit(db, ctx, "deployment.published", deployment_id)


@router.post("/v1/deployments", status_code=201)
def deploy(body: DeploymentInput, ctx: Access = Depends(permit("deployments:write"))):
    with connect() as db:
        row = one(
            db.execute(
                """INSERT INTO deployments(workspace_id,name) VALUES (%s,%s)
            RETURNING id,name,active_revision""",
                (ctx.workspace, body.name),
            )
        )
        pin(db, ctx, row["id"], 1, body)
        return row


@router.get("/v1/deployments")
def deployments(
    limit: Page = 50,
    offset: Offset = 0,
    ctx: Access = Depends(permit("deployments:read")),
):
    with connect() as db:
        return db.execute(
            """SELECT id,name,active_revision FROM deployments WHERE workspace_id=%s
            ORDER BY created_at,id LIMIT %s OFFSET %s""",
            (ctx.workspace, limit, offset),
        ).fetchall()


@router.get("/v1/deployments/{deployment_id}/versions")
def history(
    deployment_id: UUID,
    limit: Page = 50,
    offset: Offset = 0,
    ctx: Access = Depends(permit("deployments:read")),
):
    with connect() as db:
        return db.execute(
            """
                SELECT revision,schema_version_id,provider_id,created_at FROM
                deployment_versions WHERE workspace_id=%s AND deployment_id=%s
                ORDER BY revision DESC LIMIT %s OFFSET %s
                """,
            (ctx.workspace, deployment_id, limit, offset),
        ).fetchall()


@router.post("/v1/deployments/{deployment_id}/versions", status_code=201)
def revise(
    deployment_id: UUID,
    body: Revision,
    ctx: Access = Depends(permit("deployments:write")),
):
    with connect() as db:
        one(
            db.execute(
                "SELECT id FROM deployments WHERE workspace_id=%s AND id=%s FOR UPDATE",
                (ctx.workspace, deployment_id),
            )
        )
        rev = one(
            db.execute(
                """SELECT max(revision)+1 AS n FROM deployment_versions
            WHERE workspace_id=%s AND deployment_id=%s""",
                (ctx.workspace, deployment_id),
            )
        )["n"]
        pin(db, ctx, deployment_id, rev, body)
        db.execute(
            "UPDATE deployments SET active_revision=%s WHERE workspace_id=%s AND id=%s",
            (rev, ctx.workspace, deployment_id),
        )
        return {"active_revision": rev}


@router.post("/v1/deployments/{deployment_id}/versions/{revision}/activate")
def activate(
    deployment_id: UUID,
    revision: int,
    ctx: Access = Depends(permit("deployments:write")),
):
    with connect() as db:
        row = one(
            db.execute(
                """
                    UPDATE deployments d SET active_revision=v.revision FROM
                    deployment_versions v WHERE d.id=v.deployment_id AND
                    d.workspace_id=v.workspace_id AND d.workspace_id=%s AND d.id=%s
                    AND v.revision=%s RETURNING d.active_revision
                    """,
                (ctx.workspace, deployment_id, revision),
            )
        )
        audit(db, ctx, "deployment.activated", deployment_id)
        return row


def reserve(ctx, deployment_id, idem, revision=None):
    with connect() as db:
        # One short admission transaction per workspace, released before network I/O.
        one(
            db.execute(
                "SELECT id FROM workspaces WHERE id=%s FOR UPDATE", (ctx.workspace,)
            )
        )
        config = one(
            db.execute(
                """
                    SELECT v.revision AS active_revision,s.id AS
                    version_id,s.definition,
                    s.format,p.model,p.backend,p.encrypted_key,p.id AS
                    provider_id,p.endpoint_name FROM deployments d JOIN
                    deployment_versions v ON v.deployment_id=d.id JOIN
                    schema_versions s ON s.id=v.schema_version_id JOIN providers p
                    ON p.id=v.provider_id WHERE d.workspace_id=%s AND d.id=%s AND
                    NOT p.disabled AND v.revision=coalesce(%s,d.active_revision)
                    """,
                (ctx.workspace, deployment_id, revision),
            )
        )
        if idem is not None:
            existing = db.execute(
                """SELECT id,status FROM generation_requests
                WHERE workspace_id=%s AND idempotency_key=%s""",
                (ctx.workspace, idem),
            ).fetchone()
            if existing:
                raise HTTPException(
                    409,
                    {
                        "code": "already_submitted",
                        "request_id": str(existing["id"]),
                        "status": existing["status"],
                    },
                )
        activity = one(
            db.execute(
                """
                    SELECT count(*) FILTER (WHERE created_at>now()-interval
                    '1 minute' ) AS recent, count(*) FILTER (WHERE status=
                    'running' ) AS running FROM generation_requests WHERE
                    workspace_id=%s AND (created_at>now()-interval '1 minute' OR
                    status= 'running' )
                    """,
                (ctx.workspace,),
            )
        )
        if activity["recent"] >= 30 or activity["running"] >= 2:
            raise HTTPException(
                429, {"code": "rate_limited"}, headers={"Retry-After": "60"}
            )
        row = one(
            db.execute(
                """
                    INSERT INTO generation_requests
                    (workspace_id,deployment_id,revision,idempotency_key,status)
                    VALUES (%s,%s,%s,%s, 'running' ) RETURNING id
                    """,
                (ctx.workspace, deployment_id, config["active_revision"], idem),
            )
        )
        return row["id"], config


@router.post("/v1/deployments/{deployment_id}/invoke")
def invoke(
    deployment_id: UUID,
    body: Invoke,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    ctx: Access = Depends(permit("generation:write")),
):
    return execute(deployment_id, body, idempotency_key, ctx)


def execute(deployment_id, body, idempotency_key, ctx, revision=None):
    if len(body.input.encode()) > 16384:
        raise HTTPException(413, "Input exceeds 16 KiB")
    request_id, config = reserve(ctx, deployment_id, idempotency_key, revision)
    started = monotonic()
    status = "internal_error"
    validation = {
        "complete": False,
        "syntax_valid": None,
        "grammar_valid": None,
        "schema_valid": None,
        "semantic_accuracy": None,
        "business_rule_valid": None,
    }
    code = 500
    data = None
    mask_steps = None
    output_tokens = None
    native = config["backend"] == "native"
    try:
        engine = compile_contract(config["format"], config["definition"])
        if native:
            received = dispatch(request_id, config, body)
            mask_steps, output_tokens = (
                received["mask_steps"],
                received["output_tokens"],
            )
            if received["status"] != "completed":
                raise APIError(
                    422, received["status"], "Native generation did not complete"
                )
            if not mask_steps:
                raise APIError(
                    502, "worker_error", "Worker supplied no mask measurements"
                )
            normalized = received["text"]
        else:
            schema = json.loads(config["definition"])
            token = secret_box().decrypt(config["encrypted_key"]).decode()
            if config["backend"] == "compatible":
                url = compatible.endpoint(config["endpoint_name"], ctx.workspace)
                text = compatible.generate(
                    url,
                    token,
                    config["model"],
                    body.input,
                    schema,
                    body.max_output_tokens,
                )
            else:
                text = openrouter.generate(
                    body.input,
                    schema,
                    body.max_output_tokens,
                    api_key=token,
                    model=config["model"],
                )
            validation["complete"] = True
            normalized = openrouter.canonicalize(text, schema)
        validation["complete"] = True
        structured = config["format"] == "json_schema"
        if structured:
            parsed = simplejson.loads(normalized, use_decimal=True, allow_nan=False)
            validation["syntax_valid"] = True
        result = engine.validate(normalized)
        validation.update(
            grammar_valid=result.grammar_valid, schema_valid=result.schema_valid
        )
        if (
            result.grammar_valid
            and (not structured or result.schema_valid)
            and not result.issues
        ):
            data = parsed if structured else normalized
            status, code = "completed", 200
        else:
            status, code = "validation_failed", 422
    except (ValueError, RecursionError):
        validation["syntax_valid"] = False
        status, code = "validation_failed", 422
    except APIError as exc:
        status = {
            "openrouter_incomplete": "incomplete",
            "openrouter_error": "provider_unavailable",
        }.get(exc.code, exc.code)
        code = exc.status
    finally:
        elapsed = round((monotonic() - started) * 1000)
        with connect() as db:
            db.execute(
                """
                    UPDATE generation_requests SET
                    status=%s,elapsed_ms=%s,finished_at=now() WHERE workspace_id=%s
                    AND id=%s
                    """,
                (status, elapsed, ctx.workspace, request_id),
            )
    payload = {
        "id": str(request_id),
        "status": status,
        "schema_version_id": str(config["version_id"]),
        "deployment_revision": config["active_revision"],
        "data": data,
        "validation": validation,
        "inference": {
            "provider": config["backend"],
            "model": config["model"],
            "enforcement_mode": "native" if native else "provider",
            "native_token_masking": bool(mask_steps),
            "mask_steps": mask_steps,
        },
        "timing": {"total_ms": elapsed},
        "usage": {
            "input_tokens": None,
            "output_tokens": output_tokens,
            "estimated_cost": None,
        },
    }
    return Response(
        simplejson.dumps(payload, use_decimal=True),
        code,
        media_type="application/json",
        headers={"X-Request-ID": str(request_id), "Cache-Control": "no-store"},
    )


@router.get("/v1/requests")
def requests(
    limit: Page = 50, offset: Offset = 0, ctx: Access = Depends(permit("usage:read"))
):
    with connect() as db:
        return db.execute(
            """
                SELECT
                id,deployment_id,revision,status,elapsed_ms,created_at,finished_at
                FROM generation_requests WHERE workspace_id=%s ORDER BY created_at
                DESC,id LIMIT %s OFFSET %s
                """,
            (ctx.workspace, limit, offset),
        ).fetchall()


@router.get("/v1/requests/{request_id}")
def request_by_id(request_id: UUID, ctx: Access = Depends(permit("usage:read"))):
    with connect() as db:
        return one(
            db.execute(
                """
                    SELECT
                    id,deployment_id,revision,status,elapsed_ms,created_at,finished_at
                    FROM generation_requests WHERE workspace_id=%s AND id=%s
                    """,
                (ctx.workspace, request_id),
            )
        )


@router.post("/v1/requests/{request_id}/cancel")
def cancel_native(request_id: UUID, ctx: Access = Depends(permit("generation:write"))):
    with connect() as db:
        row = db.execute(
            """UPDATE native_jobs n SET state='cancelled',payload=NULL,result=NULL
            FROM generation_requests g WHERE n.id=g.id AND g.workspace_id=%s AND g.id=%s
            AND n.state IN ('queued','claimed') RETURNING n.id""",
            (ctx.workspace, request_id),
        ).fetchone()
        if not row:
            raise HTTPException(409, "No cancellable native job")
        return {"id": request_id, "status": "cancellation_requested"}


@router.get("/v1/usage")
def usage(ctx: Access = Depends(permit("usage:read"))):
    with connect() as db:
        return db.execute(
            """
                SELECT status,count(*) AS requests,avg(elapsed_ms)::float AS
                mean_ms FROM generation_requests WHERE workspace_id=%s GROUP BY
                status ORDER BY status
                """,
            (ctx.workspace,),
        ).fetchall()


@router.get("/v1/audit-logs")
def logs(
    limit: Page = 50, offset: Offset = 0, ctx: Access = Depends(permit("audit:read"))
):
    with connect() as db:
        return db.execute(
            """SELECT id,actor_id,action,resource_id,created_at FROM audit_logs
            WHERE workspace_id=%s ORDER BY created_at DESC,id LIMIT %s OFFSET %s""",
            (ctx.workspace, limit, offset),
        ).fetchall()
