"""Workspace foundation and schema registry HTTP API."""

import os
import secrets
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError

from .accounts import router as accounts
from .contracts import (
    ContractInput,
    KeyInput,
    Member,
    Offset,
    Page,
    Sample,
    WorkspaceInput,
)
from .database import audit, connect, one
from .evaluations import router as evaluations
from .gateway import router
from .native import router as workers
from .registry import compile_contract, hash_source, source
from .security import KEY_SCOPES, Access, Identity, digest, permit, user
from .transport import PlatformTransport

app = FastAPI(title="SJN Platform", version="1")
app.add_middleware(PlatformTransport)
read_schema = permit("schemas:read")
write_schema = permit("schemas:write")
manage_keys = permit("keys:manage")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(
        {
            "error": {
                "code": "invalid_request",
                "fields": [
                    {"location": list(e["loc"]), "type": e["type"]}
                    for e in exc.errors()
                ],
            }
        },
        422,
    )


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": exc.detail}
    return JSONResponse({"error": detail}, exc.status_code, headers=exc.headers)


@app.exception_handler(OperationalError)
async def db_error(request, exc):
    return JSONResponse({"error": {"code": "database_unavailable"}}, 503)


@app.get("/health/live")
def live():
    return {"status": "live"}


@app.get("/health/ready")
def ready():
    with connect() as db:
        if not db.execute(
            "SELECT to_regclass('public.generation_requests') AS installed"
        ).fetchone()["installed"]:
            raise HTTPException(503, "Apply platform migrations")
    return {"status": "ready"}


@app.get("/v1/me")
def me(actor: Identity = Depends(user)):
    with connect() as db:
        db.execute(
            "INSERT INTO users(id) VALUES (%s) ON CONFLICT DO NOTHING", (actor.id,)
        )
    return {"id": actor.id}


@app.post("/v1/workspaces", status_code=201)
def new_workspace(body: WorkspaceInput, actor: Identity = Depends(user)):
    with connect() as db:
        db.execute(
            "INSERT INTO users(id) VALUES (%s) ON CONFLICT DO NOTHING", (actor.id,)
        )
        if body.organization_id:
            one(
                db.execute(
                    "SELECT id FROM organizations WHERE owner_id=%s AND id=%s",
                    (actor.id, body.organization_id),
                )
            )
        space = one(
            db.execute(
                """INSERT INTO workspaces(name,organization_id)
            VALUES (%s,%s) RETURNING id,name""",
                (body.name, body.organization_id),
            )
        )
        db.execute(
            "INSERT INTO workspace_members VALUES (%s,%s,'owner')",
            (space["id"], actor.id),
        )
        audit(db, Access(space["id"], actor.id), "workspace.created", space["id"])
    return space


@app.get("/v1/workspaces")
def workspaces(limit: Page = 50, offset: Offset = 0, actor: Identity = Depends(user)):
    with connect() as db:
        return db.execute(
            """SELECT w.id,w.name,m.role FROM workspaces w
            JOIN workspace_members m ON w.id=m.workspace_id WHERE m.user_id=%s
            ORDER BY w.created_at,w.id LIMIT %s OFFSET %s""",
            (actor.id, limit, offset),
        ).fetchall()


@app.put("/v1/members")
def member(body: Member, ctx: Access = Depends(permit("members:manage"))):
    with connect() as db:
        if not db.execute(
            "SELECT id FROM users WHERE id=%s", (body.user_id,)
        ).fetchone():
            raise HTTPException(404, "User must sign in before joining a workspace")
        changed = db.execute(
            """INSERT INTO workspace_members VALUES (%s,%s,%s)
            ON CONFLICT (workspace_id,user_id) DO UPDATE SET role=excluded.role
            WHERE workspace_members.role <> 'owner' RETURNING role""",
            (ctx.workspace, body.user_id, body.role),
        ).fetchone()
        if not changed:
            raise HTTPException(409, "Owner role is protected")
        audit(db, ctx, "membership.updated", body.user_id)
    return changed


def issue(db, ctx, name, scopes, expires):
    mode = os.environ.get("SJN_KEY_MODE", "live")
    if mode not in {"test", "live"}:
        raise RuntimeError("Invalid SJN_KEY_MODE")
    token = f"sjn_{mode}_" + secrets.token_urlsafe(32)
    row = one(
        db.execute(
            """INSERT INTO api_keys(workspace_id,name,prefix,digest,scopes,expires_at)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,name,prefix,scopes,expires_at""",
            (ctx.workspace, name, token[:16], digest(token), scopes, expires),
        )
    )
    audit(db, ctx, "key.issued", row["id"])
    return {**row, "key": token}


@app.post("/v1/api-keys", status_code=201)
def new_key(body: KeyInput, ctx: Access = Depends(manage_keys)):
    if not set(body.scopes) <= KEY_SCOPES:
        raise HTTPException(422, "Unsupported API key scopes")
    if body.expires_at.tzinfo is None or body.expires_at <= datetime.now(UTC):
        raise HTTPException(422, "Expiration must be in the future with a timezone")
    with connect() as db:
        return issue(db, ctx, body.name, sorted(set(body.scopes)), body.expires_at)


@app.get("/v1/api-keys")
def keys(limit: Page = 50, offset: Offset = 0, ctx: Access = Depends(manage_keys)):
    with connect() as db:
        return db.execute(
            """
                SELECT id,name,prefix,scopes,expires_at,last_used_at,revoked_at
                FROM api_keys WHERE workspace_id=%s ORDER BY created_at DESC,id
                LIMIT %s OFFSET %s
                """,
            (ctx.workspace, limit, offset),
        ).fetchall()


def revoke(db, ctx, key_id):
    row = one(
        db.execute(
            """UPDATE api_keys SET revoked_at=now() WHERE workspace_id=%s AND id=%s
        AND revoked_at IS NULL RETURNING name,scopes,expires_at""",
            (ctx.workspace, key_id),
        )
    )
    audit(db, ctx, "key.revoked", key_id)
    return row


@app.delete("/v1/api-keys/{key_id}", status_code=204)
def revoke_key(key_id: UUID, ctx: Access = Depends(manage_keys)):
    with connect() as db:
        revoke(db, ctx, key_id)


@app.post("/v1/api-keys/{key_id}/rotate")
def rotate_key(key_id: UUID, ctx: Access = Depends(manage_keys)):
    with connect() as db:
        old = revoke(db, ctx, key_id)
        if old["expires_at"] <= datetime.now(UTC):
            raise HTTPException(409, "Expired key requires a new grant")
        return issue(db, ctx, old["name"], old["scopes"], old["expires_at"])


@app.post("/v1/schemas", status_code=201)
def new_schema(body: ContractInput, ctx: Access = Depends(write_schema)):
    raw = source(body.format, body.definition)
    with connect() as db:
        row = one(
            db.execute(
                """INSERT INTO schemas(workspace_id,name,format,definition)
            VALUES (%s,%s,%s,%s) RETURNING id,name,format""",
                (ctx.workspace, body.name, body.format, raw),
            )
        )
        audit(db, ctx, "schema.created", row["id"])
        return row


@app.get("/v1/schemas")
def schemas(
    q: str = "",
    limit: Page = 50,
    offset: Offset = 0,
    ctx: Access = Depends(read_schema),
):
    with connect() as db:
        return db.execute(
            """
                SELECT id,name,format,updated_at FROM schemas WHERE workspace_id=%s
                AND NOT archived AND strpos(lower(name),lower(%s))>0 ORDER BY
                updated_at DESC,id LIMIT %s OFFSET %s
                """,
            (ctx.workspace, q, limit, offset),
        ).fetchall()


@app.get("/v1/schemas/{schema_id}")
def schema(schema_id: UUID, ctx: Access = Depends(read_schema)):
    with connect() as db:
        return one(
            db.execute(
                """SELECT id,name,format,definition,archived,updated_at FROM schemas
            WHERE workspace_id=%s AND id=%s""",
                (ctx.workspace, schema_id),
            )
        )


@app.patch("/v1/schemas/{schema_id}")
def edit_schema(
    schema_id: UUID, body: ContractInput, ctx: Access = Depends(write_schema)
):
    raw = source(body.format, body.definition)
    with connect() as db:
        row = one(
            db.execute(
                """UPDATE schemas SET name=%s,format=%s,definition=%s,updated_at=now()
            WHERE workspace_id=%s AND id=%s AND NOT archived RETURNING id,updated_at""",
                (body.name, body.format, raw, ctx.workspace, schema_id),
            )
        )
        audit(db, ctx, "schema.edited", schema_id)
        return row


@app.delete("/v1/schemas/{schema_id}", status_code=204)
def archive(schema_id: UUID, ctx: Access = Depends(write_schema)):
    with connect() as db:
        one(
            db.execute(
                """UPDATE schemas SET archived=true WHERE workspace_id=%s AND id=%s
            RETURNING id""",
                (ctx.workspace, schema_id),
            )
        )
        audit(db, ctx, "schema.archived", schema_id)


@app.post("/v1/schemas/{schema_id}/compile")
def compile_draft(schema_id: UUID, ctx: Access = Depends(read_schema)):
    row = schema(schema_id, ctx)
    engine = compile_contract(row["format"], row["definition"])
    return {
        "native_compilable": True,
        "profile": asdict(engine.capabilities) if engine.capabilities else None,
        "provider_verified": None,
    }


@app.post("/v1/schemas/{schema_id}/validate")
def validate(schema_id: UUID, body: Sample, ctx: Access = Depends(read_schema)):
    row = schema(schema_id, ctx)
    return asdict(
        compile_contract(row["format"], row["definition"]).validate(body.output)
    )


@app.post("/v1/schemas/{schema_id}/publish", status_code=201)
def publish(schema_id: UUID, ctx: Access = Depends(write_schema)):
    with connect() as db:
        row = one(
            db.execute(
                """SELECT format,definition FROM schemas WHERE workspace_id=%s
            AND id=%s AND NOT archived FOR UPDATE""",
                (ctx.workspace, schema_id),
            )
        )
        fmt, raw = row["format"], row["definition"]
        compile_contract(fmt, raw)
        published = one(
            db.execute(
                """
                    INSERT INTO schema_versions
                    (workspace_id,schema_id,version,format,definition,content_hash,compiler_version)
                    SELECT %s,%s,coalesce(max(version),0)+1,%s,%s,%s,%s FROM
                    schema_versions WHERE workspace_id=%s AND schema_id=%s
                    RETURNING id,version,content_hash
                    """,
                (
                    ctx.workspace,
                    schema_id,
                    fmt,
                    raw,
                    hash_source(fmt, raw),
                    version("sjn-grammar"),
                    ctx.workspace,
                    schema_id,
                ),
            )
        )
        audit(db, ctx, "schema.published", published["id"])
        return published


@app.get("/v1/schemas/{schema_id}/versions")
def versions(
    schema_id: UUID,
    limit: Page = 50,
    offset: Offset = 0,
    ctx: Access = Depends(read_schema),
):
    with connect() as db:
        return db.execute(
            """
                SELECT
                id,version,content_hash,compiler_version,published_at,definition,format
                FROM schema_versions WHERE workspace_id=%s AND schema_id=%s ORDER
                BY version DESC LIMIT %s OFFSET %s
                """,
            (ctx.workspace, schema_id, limit, offset),
        ).fetchall()


app.include_router(router)
app.include_router(evaluations)
app.include_router(workers)
app.include_router(accounts)
