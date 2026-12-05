"""Outbound authenticated worker protocol and bounded transient job storage."""

import json
import secrets
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from sjn_grammar.server.errors import APIError

from .contracts import Input, Named
from .database import audit, connect, one
from .security import Access, digest, permit, secret_box

router = APIRouter()


class Worker(Named):
    model: str = Field(min_length=1, max_length=200)


class Result(Input):
    status: str = Field(max_length=48)
    text: str = Field(max_length=65536)
    output_tokens: int = Field(ge=0, le=2048)
    mask_steps: int = Field(ge=0, le=2049)


@router.post("/v1/workers", status_code=201)
def register(body: Worker, ctx: Access = Depends(permit("providers:write"))):
    token = "sjn_worker_" + secrets.token_urlsafe(32)
    with connect() as db:
        provider = one(
            db.execute(
                """INSERT INTO providers(workspace_id,name,model,backend)
            VALUES (%s,%s,%s,'native') RETURNING id,name,model""",
                (ctx.workspace, body.name, body.model),
            )
        )
        db.execute(
            """
                INSERT INTO inference_workers(provider_id,workspace_id,digest)
                VALUES (%s,%s,%s)
                """,
            (provider["id"], ctx.workspace, digest(token)),
        )
        audit(db, ctx, "worker.registered", provider["id"])
        return {**provider, "worker_token": token}


@router.delete("/v1/workers/{provider_id}", status_code=204)
def revoke_worker(provider_id: UUID, ctx: Access = Depends(permit("providers:write"))):
    with connect() as db:
        one(
            db.execute(
                """UPDATE inference_workers SET revoked=true WHERE workspace_id=%s
            AND provider_id=%s RETURNING provider_id""",
                (ctx.workspace, provider_id),
            )
        )
        db.execute(
            """UPDATE native_jobs SET state='cancelled',payload=NULL,result=NULL
            WHERE provider_id=%s""",
            (provider_id,),
        )
        audit(db, ctx, "worker.revoked", provider_id)


def worker_identity(
    auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
):
    if auth is None or not auth.credentials.startswith("sjn_worker_"):
        raise HTTPException(401, "Worker credential required")
    with connect() as db:
        row = db.execute(
            """UPDATE inference_workers SET last_seen=now() WHERE digest=%s
            AND NOT revoked RETURNING provider_id""",
            (digest(auth.credentials),),
        ).fetchone()
        if not row:
            raise HTTPException(401, "Invalid worker credential")
        return row["provider_id"]


@router.post("/v1/worker/claim")
def claim(provider: UUID = Depends(worker_identity)):
    with connect() as db:
        locked = db.execute(
            """
                SELECT id,payload FROM native_jobs WHERE provider_id=%s AND state=
                'queued' AND expires_at>now() ORDER BY expires_at FOR UPDATE SKIP
                LOCKED LIMIT 1
                """,
            (provider,),
        ).fetchone()
        if locked is None:
            return Response(status_code=204)
        db.execute(
            "UPDATE native_jobs SET state='claimed',payload=NULL WHERE id=%s",
            (locked["id"],),
        )
        return {
            "id": locked["id"],
            **json.loads(secret_box().decrypt(locked["payload"])),
        }


@router.post("/v1/worker/jobs/{job_id}/finish", status_code=204)
def finish(job_id: UUID, body: Result, provider: UUID = Depends(worker_identity)):
    with connect() as db:
        one(
            db.execute(
                """
                    UPDATE native_jobs SET state= 'finished' ,result=%s WHERE id=%s
                    AND provider_id=%s AND state= 'claimed' AND expires_at>now()
                    RETURNING id
                    """,
                (
                    secret_box().encrypt(body.model_dump_json().encode()),
                    job_id,
                    provider,
                ),
            )
        )


@router.get("/v1/worker/jobs/{job_id}/active")
def active(job_id: UUID, provider: UUID = Depends(worker_identity)):
    with connect() as db:
        one(
            db.execute(
                """
                    SELECT id FROM native_jobs WHERE id=%s AND provider_id=%s AND
                    state= 'claimed' AND expires_at>now()
                    """,
                (job_id, provider),
            )
        )
    return {"active": True}


def dispatch(request_id, config, body):
    encrypted = secret_box().encrypt(
        json.dumps(
            {
                "format": config["format"],
                "definition": config["definition"],
                "model": config["model"],
                "prompt": body.input,
                "max_tokens": body.max_output_tokens,
            }
        ).encode()
    )
    with connect() as db:
        available = db.execute(
            """
                SELECT provider_id FROM inference_workers WHERE provider_id=%s AND
                NOT revoked AND last_seen>now()-interval '30 seconds'
                """,
            (config["provider_id"],),
        ).fetchone()
        if not available:
            raise APIError(503, "worker_unavailable", "No recent worker heartbeat")
        db.execute(
            """INSERT INTO native_jobs(id,provider_id,state,payload,expires_at)
            VALUES (%s,%s,'queued',%s,now()+interval '55 seconds')""",
            (request_id, config["provider_id"], encrypted),
        )
    deadline = time.monotonic() + 55
    try:
        while time.monotonic() < deadline:
            with connect() as db:
                job = one(
                    db.execute(
                        "SELECT state,result FROM native_jobs WHERE id=%s",
                        (request_id,),
                    )
                )
                if job["state"] == "finished":
                    return json.loads(secret_box().decrypt(job["result"]))
                if job["state"] == "cancelled":
                    raise APIError(409, "cancelled", "Native request cancelled")
            time.sleep(0.25)
        raise APIError(504, "timeout", "Native worker missed its deadline")
    finally:
        with connect() as db:
            db.execute("DELETE FROM native_jobs WHERE id=%s", (request_id,))
