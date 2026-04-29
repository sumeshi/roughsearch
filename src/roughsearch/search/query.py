from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SearchFilters(BaseModel):
    tags: list[str] | None = None
    source: str | None = None


class SearchQuery(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    language: str | None = None
    filters: SearchFilters | None = None
    highlight: bool = True
    include_body: bool = False
    group_by_parent: bool = False


class SearchHit(BaseModel):
    id: str
    parent_id: str | None = None
    chunk_id: str | None = None
    score: float
    title: str
    heading_path: str | None = None
    snippet: str
    body: str | None = None
    language: str
    metadata: dict[str, Any]
    source_uri: str | None = None


class SearchResponse(BaseModel):
    query: str
    total: int
    hits: list[SearchHit]
