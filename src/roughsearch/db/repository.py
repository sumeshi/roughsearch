from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from roughsearch.analyzers.base import Analyzer
from roughsearch.db.connection import DuckDBManager
from roughsearch.db.schema import FTS_SCHEMA_NAME
from roughsearch.defaults import DEFAULT_LANGUAGE


@dataclass(slots=True)
class StoredDocument:
    id: str
    parent_id: str | None
    chunk_id: str | None
    chunk_index: int
    title: str
    heading_path: str | None
    body: str
    language: str
    title_tokens: str
    body_tokens: str
    search_tokens: str
    metadata_json: str
    source_uri: str | None
    content_hash: str
    document_length: int
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None


class DocumentRepository:
    def __init__(self, db: DuckDBManager) -> None:
        self.db = db

    def _row_to_document(self, row: tuple[Any, ...]) -> StoredDocument:
        return StoredDocument(*row)

    def upsert_documents(self, documents: Iterable[StoredDocument]) -> int:
        now = utcnow()
        rows = [
            (
                doc.id,
                doc.parent_id,
                doc.chunk_id,
                doc.chunk_index,
                doc.title,
                doc.heading_path,
                doc.body,
                doc.language,
                doc.title_tokens,
                doc.body_tokens,
                doc.search_tokens,
                doc.metadata_json,
                doc.source_uri,
                doc.content_hash,
                doc.document_length,
                now,
                now,
            )
            for doc in documents
        ]
        if not rows:
            return 0
        self.db.executemany(
            """
            INSERT INTO documents (
                id, parent_id, chunk_id, chunk_index, title, heading_path, body, language,
                title_tokens, body_tokens, search_tokens, metadata_json, source_uri,
                content_hash, document_length, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (id) DO UPDATE SET
                parent_id = excluded.parent_id,
                chunk_id = excluded.chunk_id,
                chunk_index = excluded.chunk_index,
                title = excluded.title,
                heading_path = excluded.heading_path,
                body = excluded.body,
                language = excluded.language,
                title_tokens = excluded.title_tokens,
                body_tokens = excluded.body_tokens,
                search_tokens = excluded.search_tokens,
                metadata_json = excluded.metadata_json,
                source_uri = excluded.source_uri,
                content_hash = excluded.content_hash,
                document_length = excluded.document_length,
                updated_at = excluded.updated_at,
                deleted_at = NULL
            """,
            rows,
        )
        return len(rows)

    def get_document(self, doc_id: str) -> StoredDocument | None:
        row = self.db.execute(
            """
            SELECT id, parent_id, chunk_id, chunk_index, title, heading_path, body, language,
                   title_tokens, body_tokens, search_tokens, metadata_json, source_uri,
                   content_hash, document_length, created_at, updated_at, deleted_at
            FROM documents
            WHERE id = ? AND deleted_at IS NULL
            """,
            (doc_id,),
        ).fetchone()
        return self._row_to_document(row) if row else None

    def delete_document(self, doc_id: str) -> bool:
        row = self.db.execute(
            """
            UPDATE documents
            SET deleted_at = CURRENT_TIMESTAMP
            WHERE id = ? AND deleted_at IS NULL
            RETURNING id
            """,
            (doc_id,),
        ).fetchone()
        return row is not None

    def list_documents(self, language: str | None = None) -> list[StoredDocument]:
        if language:
            rows = self.db.execute(
                """
                SELECT id, parent_id, chunk_id, chunk_index, title, heading_path, body, language,
                       title_tokens, body_tokens, search_tokens, metadata_json, source_uri,
                       content_hash, document_length, created_at, updated_at, deleted_at
                FROM documents
                WHERE deleted_at IS NULL AND language = ?
                ORDER BY updated_at DESC
                """,
                (language,),
            ).fetchall()
        else:
            rows = self.db.execute(
                """
                SELECT id, parent_id, chunk_id, chunk_index, title, heading_path, body, language,
                       title_tokens, body_tokens, search_tokens, metadata_json, source_uri,
                       content_hash, document_length, created_at, updated_at, deleted_at
                FROM documents
                WHERE deleted_at IS NULL
                ORDER BY updated_at DESC
                """
            ).fetchall()
        return [self._row_to_document(row) for row in rows]

    def get_documents_by_ids(self, ids: list[str]) -> dict[str, StoredDocument]:
        if not ids:
            return {}
        placeholders = ", ".join("?" for _ in ids)
        rows = self.db.execute(
            f"""
            SELECT id, parent_id, chunk_id, chunk_index, title, heading_path, body, language,
                   title_tokens, body_tokens, search_tokens, metadata_json, source_uri,
                   content_hash, document_length, created_at, updated_at, deleted_at
            FROM documents
            WHERE deleted_at IS NULL AND id IN ({placeholders})
            """,
            ids,
        ).fetchall()
        return {row[0]: self._row_to_document(row) for row in rows}

    def fts_search(
        self,
        query: str,
        language: str | None = None,
        limit: int = 500,
    ) -> list[tuple[str, float, datetime | None, datetime | None]]:
        sql = f"""
            SELECT
                d.id,
                {FTS_SCHEMA_NAME}.match_bm25(d.id, ?) AS score,
                d.updated_at,
                d.created_at
            FROM documents d
            WHERE d.deleted_at IS NULL
              AND (? IS NULL OR d.language = ?)
              AND {FTS_SCHEMA_NAME}.match_bm25(d.id, ?) IS NOT NULL
            ORDER BY score DESC, d.updated_at DESC
            LIMIT ?
        """
        params: list[Any] = [query, language, language, query, limit]
        rows = self.db.execute(sql, tuple(params)).fetchall()
        return [(row[0], float(row[1]), row[2], row[3]) for row in rows]

    def stats(self) -> dict[str, Any]:
        total_docs = self.db.execute(
            "SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL"
        ).fetchone()[0]
        by_language = self.db.execute(
            """
            SELECT language, COUNT(*)
            FROM documents
            WHERE deleted_at IS NULL
            GROUP BY language
            ORDER BY language
            """
        ).fetchall()
        return {
            "total_documents": total_docs,
            "languages": {language: count for language, count in by_language},
        }

    def reanalyze(self, analyzers: dict[str, Analyzer], progress: bool = False) -> int:
        rows = self.db.execute(
            """
            SELECT id, title, body, language
            FROM documents
            WHERE deleted_at IS NULL
            """
        ).fetchall()
        if not rows:
            self.db.rebuild_fts_index()
            return 0
        now = utcnow()
        iterator = rows
        if progress:
            from tqdm import tqdm

            iterator = tqdm(rows, desc="Reanalyzing documents", unit="doc")
        for doc_id, title, body, language in iterator:
            analyzer = analyzers.get(language, analyzers[DEFAULT_LANGUAGE])
            self.db.execute(
                """
                UPDATE documents
                SET search_tokens = ?,
                    title_tokens = ?,
                    body_tokens = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    analyzer.build_search_tokens(title, body),
                    analyzer.analyze(title).joined,
                    analyzer.analyze(body).joined,
                    now,
                    doc_id,
                ),
            )
        self.db.rebuild_fts_index()
        return len(rows)

    def optimize(self) -> None:
        self.db.execute("CHECKPOINT")

    def reindex(self) -> None:
        self.db.rebuild_fts_index()


def compute_hash(title: str, body: str, metadata: dict[str, Any]) -> str:
    payload = json.dumps({"title": title, "body": body, "metadata": metadata}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def utcnow() -> datetime:
    return datetime.now(UTC)
