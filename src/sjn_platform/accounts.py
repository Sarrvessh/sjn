"""Organizations and single-use, email-bound workspace invitations."""

import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field

from .contracts import Input, Named, Offset, Page
from .database import audit, connect, one
from .security import Access, Identity, digest, permit, user

router = APIRouter()


class Invite(Input):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+$")
    role: Literal["administrator", "developer", "viewer"]


class Accept(Input):
    token: str = Field(min_length=32, max_length=100)


@router.post("/v1/organizations", status_code=201)
def organization(body: Named, actor: Identity = Depends(user)):
    with connect() as db:
        db.execute(
            "INSERT INTO users(id) VALUES (%s) ON CONFLICT DO NOTHING", (actor.id,)
        )
        return one(
            db.execute(
                """
                    INSERT INTO organizations(name,owner_id) VALUES (%s,%s)
                    RETURNING id,name
                    """,
                (body.name, actor.id),
            )
        )


@router.get("/v1/organizations")
def organizations(
    limit: Page = 50, offset: Offset = 0, actor: Identity = Depends(user)
):
    with connect() as db:
        return db.execute(
            """
                SELECT DISTINCT o.id,o.name FROM organizations o LEFT JOIN
                workspaces w ON w.organization_id=o.id LEFT JOIN workspace_members
                m ON m.workspace_id=w.id WHERE o.owner_id=%s OR m.user_id=%s ORDER
                BY o.name,o.id LIMIT %s OFFSET %s
                """,
            (actor.id, actor.id, limit, offset),
        ).fetchall()


@router.post("/v1/invitations", status_code=201)
def invite(body: Invite, ctx: Access = Depends(permit("members:manage"))):
    token = secrets.token_urlsafe(36)
    with connect() as db:
        row = one(
            db.execute(
                """INSERT INTO invitations(workspace_id,email,role,digest,expires_at)
            VALUES (%s,%s,%s,%s,now()+interval '2 days') RETURNING id,expires_at""",
                (ctx.workspace, body.email.casefold(), body.role, digest(token)),
            )
        )
        audit(db, ctx, "invitation.created", row["id"])
        return {**row, "token": token}


@router.post("/v1/invitations/accept")
def accept(body: Accept, actor: Identity = Depends(user)):
    with connect() as db:
        row = one(
            db.execute(
                """
                    UPDATE invitations SET accepted_at=now() WHERE digest=%s AND
                    email=%s AND expires_at>now() AND accepted_at IS NULL RETURNING
                    id,workspace_id,role
                    """,
                (digest(body.token), actor.email.casefold()),
            )
        )
        db.execute(
            "INSERT INTO users(id) VALUES (%s) ON CONFLICT DO NOTHING", (actor.id,)
        )
        db.execute(
            """
                INSERT INTO workspace_members VALUES (%s,%s,%s) ON CONFLICT DO
                NOTHING
                """,
            (row["workspace_id"], actor.id, row["role"]),
        )
        audit(
            db, Access(row["workspace_id"], actor.id), "invitation.accepted", row["id"]
        )
        return {"workspace_id": row["workspace_id"]}


@router.delete("/v1/members/{user_id}", status_code=204)
def remove_member(user_id: UUID, ctx: Access = Depends(permit("members:manage"))):
    with connect() as db:
        one(
            db.execute(
                """DELETE FROM workspace_members WHERE workspace_id=%s AND user_id=%s
            AND role<>'owner' RETURNING user_id""",
                (ctx.workspace, user_id),
            )
        )
        audit(db, ctx, "member.removed", user_id)
