"""Transport contracts for the platform API."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

Name = Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]
Page = Annotated[int, Field(ge=1, le=100)]
Offset = Annotated[int, Field(ge=0, le=1000000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Named(Input):
    name: Name


class WorkspaceInput(Named):
    organization_id: UUID | None = None


class KeyInput(Named):
    scopes: list[str] = Field(min_length=1, max_length=12)
    expires_at: datetime


class Member(Input):
    user_id: UUID
    role: Literal["administrator", "developer", "viewer"]


class ContractInput(Named):
    format: Literal["json_schema", "ebnf"] = "json_schema"
    definition: dict | str


class ProviderInput(Named):
    backend: Literal["openrouter", "compatible"] = "openrouter"
    endpoint_name: Name | None = None
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr = Field(min_length=1, max_length=1024)


class Revision(Input):
    schema_version_id: UUID
    provider_id: UUID


class NewCredential(Input):
    api_key: SecretStr = Field(min_length=1, max_length=1024)


class DeploymentInput(Revision):
    name: Name


class Invoke(Input):
    input: str = Field(min_length=1, max_length=16384)
    max_output_tokens: int = Field(default=512, ge=1, le=2048)


class Sample(Input):
    output: str = Field(max_length=65536)
