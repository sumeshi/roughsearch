from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from roughsearch.search.query import SearchQuery, SearchResponse


class DocumentIn(BaseModel):
    id: str = Field(min_length=1)
    title: str = ""
    body: str = Field(min_length=1)
    language: str | None = Field(default=None, min_length=2, max_length=8)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_uri: str | None = None
    parent_id: str | None = None
    chunk_id: str | None = None
    chunk_index: int = 0
    heading_path: str | None = None


class DocumentUpdateIn(BaseModel):
    title: str = ""
    body: str = Field(min_length=1)
    language: str | None = Field(default=None, min_length=2, max_length=8)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_uri: str | None = None
    parent_id: str | None = None
    chunk_id: str | None = None
    chunk_index: int = 0
    heading_path: str | None = None


class BulkDocumentsIn(BaseModel):
    documents: list[DocumentIn] = Field(min_length=1, max_length=1000)


class DocumentOut(DocumentIn):
    deleted_at: str | None = None


class DocumentListOut(BaseModel):
    id: str
    title: str
    language: str
    source_uri: str | None = None
    body_preview: str
    updated_at: str | None = None


class StatsResponse(BaseModel):
    total_documents: int
    languages: dict[str, int]


class OperationResponse(BaseModel):
    ok: bool = True
    count: int | None = None
    detail: str | None = None


__all__ = [
    "BulkDocumentsIn",
    "DocumentIn",
    "DocumentListOut",
    "DocumentOut",
    "DocumentUpdateIn",
    "OperationResponse",
    "SearchQuery",
    "SearchResponse",
    "StatsResponse",
]
