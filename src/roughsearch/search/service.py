from __future__ import annotations

import json
from typing import Any

from roughsearch.analyzers.base import Analyzer
from roughsearch.db.repository import DocumentRepository, StoredDocument
from roughsearch.defaults import DEFAULT_LANGUAGE
from roughsearch.search.highlight import make_snippet
from roughsearch.search.query import SearchHit, SearchQuery, SearchResponse


class SearchService:
    def __init__(self, repository: DocumentRepository, analyzers: dict[str, Analyzer]) -> None:
        self.repository = repository
        self.analyzers = analyzers

    def _matches_filters(self, metadata: dict[str, Any], filters: Any) -> bool:
        if not filters:
            return True
        if filters.source and metadata.get("source") != filters.source:
            return False
        if filters.tags:
            tags = set(metadata.get("tags", []))
            if not set(filters.tags).issubset(tags):
                return False
        return True

    def search(self, request: SearchQuery) -> SearchResponse:
        language = request.language
        analyzer = self.analyzers.get(language or DEFAULT_LANGUAGE, self.analyzers[DEFAULT_LANGUAGE])
        query_tokens = analyzer.normalize_query(request.query)
        if not query_tokens:
            return SearchResponse(query=request.query, total=0, hits=[])
        fts_query = " ".join(query_tokens)
        matches = self.repository.fts_search(
            fts_query,
            language=language,
            limit=max(request.offset + request.limit, 500),
        )
        documents_by_id = self.repository.get_documents_by_ids([doc_id for doc_id, _, _, _ in matches])
        scored: list[tuple[float, StoredDocument, dict[str, Any]]] = []
        for doc_id, score, _, _ in matches:
            document = documents_by_id.get(doc_id)
            if document is None:
                continue
            metadata = json.loads(document.metadata_json)
            if not self._matches_filters(metadata, request.filters):
                continue
            scored.append((score, document, metadata))
        scored.sort(key=lambda item: (item[0], item[1].updated_at or item[1].created_at), reverse=True)
        if request.group_by_parent:
            seen: set[str] = set()
            grouped: list[tuple[float, StoredDocument, dict[str, Any]]] = []
            for item in scored:
                key = item[1].parent_id or item[1].id
                if key in seen:
                    continue
                seen.add(key)
                grouped.append(item)
            scored = grouped
        total = len(scored)
        paged = scored[request.offset : request.offset + request.limit]
        hits = [
            SearchHit(
                id=document.id,
                parent_id=document.parent_id,
                chunk_id=document.chunk_id,
                score=round(score, 4),
                title=document.title,
                heading_path=document.heading_path,
                snippet=make_snippet(document.body, query_tokens, analyzer) if request.highlight else document.body[:180],
                body=document.body if request.include_body else None,
                language=document.language,
                metadata=metadata,
                source_uri=document.source_uri,
            )
            for score, document, metadata in paged
        ]
        return SearchResponse(query=request.query, total=total, hits=hits)
