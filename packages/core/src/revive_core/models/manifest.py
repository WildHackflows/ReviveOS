"""Domain model for a Revive capsule manifest."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ManifestSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo: str
    commit: str = Field(min_length=7)

    @field_validator("repo")
    @classmethod
    def repo_must_be_uri(cls, value: str) -> str:
        parsed = urlparse(value)
        if not parsed.scheme:
            raise ValueError("repo must be a URI")
        return value


class ManifestBehavior(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compatibility: str


class ManifestScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: float = Field(ge=0, le=100)
    components: dict[str, Any]


class ManifestProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence: list[str]
    llm_traces: list[str]


class Manifest(BaseModel):
    """Field-for-field mirror of schemas/revive-manifest.schema.json."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["revive/v1"]
    source: ManifestSource
    genome_ref: str
    behavior: ManifestBehavior
    score: ManifestScore
    patches: list[str]
    sbom_digest: str = Field(min_length=1)
    provenance: ManifestProvenance
    status: Literal["alive", "partial", "dead"]


__all__ = ["Manifest", "ManifestSource", "ManifestBehavior", "ManifestScore", "ManifestProvenance"]
