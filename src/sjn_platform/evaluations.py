"""Persistent evaluation datasets, pinned runs and per-example exports."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field

from .contracts import Input, Named, Offset, Page
from .database import audit, connect, one
from .security import Access, permit

router = APIRouter()


class Example(Input):
    input: str = Field(min_length=1, max_length=16384)
    expected: dict


class Dataset(Named):
    items: list[Example] = Field(min_length=1, max_length=50)


class Run(Input):
    dataset_id: UUID
    deployment_id: UUID


@router.post("/v1/datasets", status_code=201)
def create_dataset(body: Dataset, ctx: Access = Depends(permit("evaluations:write"))):
    with connect() as db:
        dataset = one(
            db.execute(
                """INSERT INTO evaluation_datasets(workspace_id,name)
            VALUES (%s,%s) RETURNING id,name""",
                (ctx.workspace, body.name),
            )
        )
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO evaluation_dataset_items VALUES (%s,%s,%s,%s)""",
                [
                    (dataset["id"], i, item.input, Jsonb(item.expected))
                    for i, item in enumerate(body.items)
                ],
            )
        audit(db, ctx, "dataset.created", dataset["id"])
        return dataset


@router.get("/v1/datasets")
def datasets(
    limit: Page = 50, offset: Offset = 0, ctx: Access = Depends(permit("usage:read"))
):
    with connect() as db:
        return db.execute(
            """SELECT id,name,created_at FROM evaluation_datasets WHERE workspace_id=%s
            ORDER BY created_at DESC,id LIMIT %s OFFSET %s""",
            (ctx.workspace, limit, offset),
        ).fetchall()


@router.post("/v1/evaluations", status_code=202)
def queue(body: Run, ctx: Access = Depends(permit("evaluations:write"))):
    with connect() as db:
        one(
            db.execute(
                "SELECT id FROM workspaces WHERE id=%s FOR UPDATE", (ctx.workspace,)
            )
        )
        pending = one(
            db.execute(
                """SELECT count(*) AS n FROM evaluation_runs WHERE workspace_id=%s
            AND status IN ('queued','running')""",
                (ctx.workspace,),
            )
        )["n"]
        if pending >= 4:
            raise HTTPException(429, "Workspace evaluation queue is full")
        row = one(
            db.execute(
                """
                    INSERT INTO evaluation_runs
                    (workspace_id,dataset_id,deployment_id,revision,actor_id,total)
                    SELECT
                    d.workspace_id,s.id,d.id,d.active_revision,%s,count(i.position)
                    FROM deployments d JOIN evaluation_datasets s ON
                    s.workspace_id=d.workspace_id JOIN evaluation_dataset_items i
                    ON i.dataset_id=s.id WHERE d.workspace_id=%s AND d.id=%s AND
                    s.id=%s GROUP BY d.id,s.id RETURNING id,status,revision,total
                    """,
                (ctx.actor, ctx.workspace, body.deployment_id, body.dataset_id),
            )
        )
        audit(db, ctx, "evaluation.queued", row["id"])
        return row


@router.get("/v1/evaluations")
def runs(
    limit: Page = 50, offset: Offset = 0, ctx: Access = Depends(permit("usage:read"))
):
    with connect() as db:
        return db.execute(
            """
                SELECT
                id,dataset_id,deployment_id,revision,status,total,exact_matches,created_at
                FROM evaluation_runs WHERE workspace_id=%s ORDER BY created_at
                DESC,id LIMIT %s OFFSET %s
                """,
            (ctx.workspace, limit, offset),
        ).fetchall()


@router.get("/v1/evaluations/{run_id}/results")
def results(run_id: UUID, ctx: Access = Depends(permit("usage:read"))):
    with connect() as db:
        one(
            db.execute(
                "SELECT id FROM evaluation_runs WHERE workspace_id=%s AND id=%s",
                (ctx.workspace, run_id),
            )
        )
        return db.execute(
            """
                SELECT position,request_id,outcome,exact_match,elapsed_ms FROM
                evaluation_results WHERE run_id=%s ORDER BY position
                """,
            (run_id,),
        ).fetchall()


@router.post("/v1/evaluations/{run_id}/cancel")
def cancel(run_id: UUID, ctx: Access = Depends(permit("evaluations:write"))):
    with connect() as db:
        row = one(
            db.execute(
                """UPDATE evaluation_runs SET status='cancelled' WHERE workspace_id=%s
            AND id=%s AND status IN ('queued','running') RETURNING id,status""",
                (ctx.workspace, run_id),
            )
        )
        audit(db, ctx, "evaluation.cancelled", run_id)
        return row
