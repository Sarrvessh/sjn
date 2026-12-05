"""Apply ordered SQL migrations atomically with a database-wide migration lock."""

import hashlib
import os
from importlib.resources import files

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(
        os.environ["SJN_DATABASE_URL"],
        row_factory=dict_row,
        connect_timeout=5,
        options="-c statement_timeout=15000",
    )


def migrate():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(19082371)")
        db.execute("""CREATE TABLE IF NOT EXISTS sjn_migrations (
            version text PRIMARY KEY, checksum text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now())""")
        for migration in sorted(
            files("sjn_platform").joinpath("migrations").iterdir(),
            key=lambda file: file.name,
        ):
            if not migration.name.endswith(".sql"):
                continue
            sql = migration.read_text(encoding="utf-8").replace("\r\n", "\n")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            row = db.execute(
                "SELECT checksum FROM sjn_migrations WHERE version=%s",
                (migration.name,),
            ).fetchone()
            if row:
                if checksum != row["checksum"]:
                    raise RuntimeError(f"Applied migration changed: {migration.name}")
                continue
            db.execute(sql)
            db.execute(
                "INSERT INTO sjn_migrations(version,checksum) VALUES (%s,%s)",
                (migration.name, checksum),
            )


def one(cursor):
    row = cursor.fetchone()
    if row is None:
        raise HTTPException(404, "Resource unavailable")
    return row


def audit(db, ctx, action, resource):
    db.execute(
        """INSERT INTO audit_logs(workspace_id,actor_id,action,resource_id)
        VALUES (%s,%s,%s,%s)""",
        (ctx.workspace, ctx.actor, action, resource),
    )


if __name__ == "__main__":
    migrate()
