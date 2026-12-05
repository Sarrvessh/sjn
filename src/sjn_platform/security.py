"""Authentication and workspace authorization for the control plane."""

import hashlib
import os
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .database import connect

READ = {"schemas:read", "deployments:read", "usage:read", "providers:read"}
WRITE = READ | {"schemas:write", "generation:write", "evaluations:write"}
ADMIN = WRITE | {"providers:write", "deployments:write", "keys:manage", "audit:read"}
ROLES = {
    "owner": ADMIN | {"members:manage"},
    "administrator": ADMIN,
    "developer": WRITE,
    "viewer": READ,
}
KEY_SCOPES = WRITE | {"deployments:write"}


@dataclass(frozen=True)
class Identity:
    id: UUID
    workspace: UUID | None = None
    scopes: frozenset[str] = frozenset()
    email: str = ""


@lru_cache
def jwks():
    issuer = os.environ["SJN_AUTH_ISSUER"].rstrip("/")
    if not issuer.startswith("https://"):
        raise RuntimeError("SJN_AUTH_ISSUER requires HTTPS")
    return jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=5)


def secret_box():
    return Fernet(os.environ["SJN_CREDENTIAL_KEY"].encode())


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def identity(
    auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
):
    if auth is None:
        raise HTTPException(401, "Bearer token required")
    token = auth.credentials
    if token.startswith("sjn_"):
        prefix = "sjn_" + os.environ.get("SJN_KEY_MODE", "live") + "_"
        if token.startswith(prefix):
            with connect() as db:
                key = db.execute(
                    """UPDATE api_keys SET last_used_at=now()
                    WHERE digest=%s AND revoked_at IS NULL AND expires_at>now()
                    RETURNING id,workspace_id,scopes""",
                    (digest(token),),
                ).fetchone()
                if key:
                    return Identity(
                        key["id"], key["workspace_id"], frozenset(key["scopes"])
                    )
        raise HTTPException(401, "Invalid or expired workspace key")
    try:
        key = jwks().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["ES256", "RS256"],
            issuer=os.environ["SJN_AUTH_ISSUER"].rstrip("/"),
            audience="authenticated",
            options={"require": ["sub", "iat", "exp", "aud", "iss", "role"]},
        )
        if claims["role"] != "authenticated" or claims.get("is_anonymous") is True:
            raise ValueError()
        return Identity(UUID(claims["sub"]), email=claims.get("email", ""))
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Identity provider unavailable") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Invalid or expired user session") from None


def user(actor: Identity = Depends(identity)):
    if actor.workspace is not None:
        raise HTTPException(403, "An individual user session is required")
    return actor


@dataclass(frozen=True)
class Access:
    workspace: UUID
    actor: UUID


def permit(scope):
    def authorize(
        actor: Identity = Depends(identity),
        workspace: UUID | None = Header(None, alias="X-Workspace-ID"),
    ):
        if actor.workspace:
            if workspace and workspace != actor.workspace:
                raise HTTPException(404, "Workspace unavailable")
            workspace = actor.workspace
            scopes = actor.scopes
        else:
            if workspace is None:
                raise HTTPException(400, "Select a workspace with X-Workspace-ID")
            with connect() as db:
                row = db.execute(
                    """SELECT role FROM workspace_members
                    WHERE workspace_id=%s AND user_id=%s""",
                    (workspace, actor.id),
                ).fetchone()
            if not row:
                raise HTTPException(404, "Workspace unavailable")
            scopes = ROLES[row["role"]]
        if scope not in scopes:
            raise HTTPException(403, "Missing permission: " + scope)
        return Access(workspace, actor.id)

    return authorize
