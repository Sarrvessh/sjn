"""Run one evaluation at a time. PostgreSQL owns the durable queue and pins."""

import json
import logging
import time

from fastapi import HTTPException

from .contracts import Invoke
from .database import connect
from .gateway import execute
from .security import Access


def canonical(value):
    # Preserve JSON types, including the distinction between true and 1.
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def run_once():
    with connect() as db:
        db.execute(
            "DELETE FROM native_jobs WHERE expires_at < now()-interval '5 minutes'"
        )
        db.execute("""
            UPDATE evaluation_runs SET status= 'interrupted' WHERE status=
            'running' AND heartbeat < now()-interval '5 minutes'
            """)
        db.execute("""
            UPDATE generation_requests SET status= 'outcome_unknown'
            ,finished_at=now() WHERE status= 'running' AND created_at <
            now()-interval '5 minutes'
            """)
        job = db.execute("""
            UPDATE evaluation_runs SET status= 'running' ,heartbeat=now() WHERE
            id=( SELECT id FROM evaluation_runs WHERE status= 'queued' ORDER BY
            created_at,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *
            """).fetchone()
    if not job:
        return False
    try:
        with connect() as db:
            items = db.execute(
                """SELECT position,input,expected FROM evaluation_dataset_items
                WHERE dataset_id=%s ORDER BY position""",
                (job["dataset_id"],),
            ).fetchall()
        for item in items:
            with connect() as db:
                if not db.execute(
                    """UPDATE evaluation_runs SET heartbeat=now() WHERE id=%s
                    AND status='running' RETURNING id""",
                    (job["id"],),
                ).fetchone():
                    return True
            request_id, elapsed, match = None, None, False
            try:
                response = execute(
                    job["deployment_id"],
                    Invoke(input=item["input"]),
                    f"eval:{job['id']}:{item['position']}",
                    Access(job["workspace_id"], job["actor_id"]),
                    job["revision"],
                )
                data = json.loads(response.body)
                outcome, request_id, elapsed = (
                    data["status"],
                    data["id"],
                    data["timing"]["total_ms"],
                )
                match = outcome == "completed" and canonical(data["data"]) == canonical(
                    item["expected"]
                )
            except HTTPException as exc:
                outcome = (
                    "rate_limited" if exc.status_code == 429 else "admission_failed"
                )
            with connect() as db:
                db.execute(
                    "INSERT INTO evaluation_results VALUES (%s,%s,%s,%s,%s,%s)",
                    (job["id"], item["position"], request_id, outcome, match, elapsed),
                )
                db.execute(
                    """
                        UPDATE evaluation_runs SET
                        exact_matches=exact_matches+%s,heartbeat=now() WHERE id=%s
                        """,
                    (int(match), job["id"]),
                )
        with connect() as db:
            db.execute(
                """
                    UPDATE evaluation_runs SET status= 'completed' WHERE id=%s AND
                    status= 'running'
                    """,
                (job["id"],),
            )
    except Exception:
        with connect() as db:
            db.execute(
                """
                    UPDATE evaluation_runs SET status= 'failed' WHERE id=%s AND
                    status= 'running'
                    """,
                (job["id"],),
            )
        logging.error("Evaluation %s failed", job["id"])
    return True


if __name__ == "__main__":
    while True:
        if not run_once():
            time.sleep(2)
