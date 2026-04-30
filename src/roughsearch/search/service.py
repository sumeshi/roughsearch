from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from roughsearch.analyzers.base import Analyzer
from roughsearch.db.repository import DocumentRepository
from roughsearch.defaults import DEFAULT_LANGUAGE
from roughsearch.search.highlight import make_snippet
from roughsearch.search.query import SearchHit, SearchQuery, SearchResponse

_FTSRow = tuple[str, float, datetime | None, datetime | None, str | None, str]


class SearchService:
    DEFAULT_CANDIDATE_LIMIT = 500
    FILTERED_CANDIDATE_LIMIT = 2000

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
        source_filter = request.filters.source if request.filters else None
        candidate_limit = max(request.offset + request.limit, self.DEFAULT_CANDIDATE_LIMIT)
        if request.group_by_parent or (request.filters and request.filters.tags):
            candidate_limit = max(request.offset + request.limit, self.FILTERED_CANDIDATE_LIMIT)

        # Phase 1: fetch IDs + scores + metadata (no body) for up to 500 matches
        matches = self.repository.fts_search(
            fts_query,
            language=language,
            source=source_filter,
            limit=candidate_limit,
        )

        # Filter, sort, group using lightweight Phase 1 data — no body transferred yet
        scored: list[tuple[float, str, str | None, datetime | None, datetime | None, dict[str, Any]]] = []
        for doc_id, score, updated_at, created_at, parent_id, metadata_json in matches:
            metadata = json.loads(metadata_json)
            if not self._matches_filters(metadata, request.filters):
                continue
            scored.append((score, doc_id, parent_id, updated_at, created_at, metadata))

        scored.sort(key=lambda item: (item[0], item[3] or item[4]), reverse=True)

        if request.group_by_parent:
            seen: set[str] = set()
            grouped: list[tuple[float, str, str | None, datetime | None, datetime | None, dict[str, Any]]] = []
            for item in scored:
                key = item[2] or item[1]
                if key in seen:
                    continue
                seen.add(key)
                grouped.append(item)
            scored = grouped

        total = len(scored)
        paged = scored[request.offset : request.offset + request.limit]

        # Phase 2: fetch full documents (including body) only for the paged results
        paged_ids = [item[1] for item in paged]
        documents_by_id = self.repository.get_documents_by_ids(paged_ids)

        hits = []
        for score, doc_id, _parent_id, _updated_at, _created_at, metadata in paged:
            document = documents_by_id.get(doc_id)
            if document is None:
                continue
            hits.append(SearchHit(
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
            ))

        return SearchResponse(query=request.query, total=total, hits=hits)
