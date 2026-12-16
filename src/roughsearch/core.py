from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from typing import Any

import duckdb

from roughsearch.analyzers.base import Analyzer
from roughsearch.analyzers.en import EnglishAnalyzer
from roughsearch.analyzers.ja_sudachi import JapaneseSudachiAnalyzer
from roughsearch.base import BaseClient
from roughsearch.db.connection import DuckDBManager
from roughsearch.db.repository import DocumentRepository, StoredDocument, compute_hash
from roughsearch.db.schema import metadata_rows
from roughsearch.defaults import DEFAULT_LANGUAGE
from roughsearch.search.query import SearchQuery, SearchResponse
from roughsearch.search.service import SearchService


def package_version() -> str:
    try:
        return version("roughsearch")
    except PackageNotFoundError:
        return "0.1.0"


def detect_language(db_path: str) -> str | None:
    try:
        conn = duckdb.connect(str(Path(db_path)), read_only=True)
        try:
            row = conn.execute(
                "SELECT value FROM app_metadata WHERE key = 'default_language'"
            ).fetchone()
        finally:
            conn.close()
        return row[0] if row else None
    except (duckdb.Error, OSError):
        return None


def build_analyzers() -> dict[str, Analyzer]:
    return {
        "ja": JapaneseSudachiAnalyzer(),
        "en": EnglishAnalyzer(),
    }


def ensure_language_available(analyzers: dict[str, Analyzer], language: str | None) -> None:
    if language != "ja":
        return
    analyzer = analyzers["ja"]
    if getattr(analyzer, "is_available", False):
        return
    raise RuntimeError(
        "Japanese analyzer is unavailable. Install roughsearch with JA support: "
        "pip install 'roughsearch[ja]'"
    )


def inspect_analysis(title: str, body: str, language: str = DEFAULT_LANGUAGE) -> dict[str, Any]:
    analyzers = build_analyzers()
    ensure_language_available(analyzers, language)
    analyzer = analyzers.get(language, analyzers[DEFAULT_LANGUAGE])

    title_tokens = analyzer.tokenize(title)
    body_tokens = analyzer.tokenize(body)
    search_tokens = analyzer.build_search_tokens(title, body).split()
    counts = Counter(search_tokens)

    def split_tokens(tokens: list[str]) -> dict[str, list[str]]:
        return {
            "non_ascii": [token for token in tokens if not token.isascii()],
            "ascii": [token for token in tokens if token.isascii()],
        }

    return {
        "language": language,
        "title": title,
        "body_preview": body[:200],
        "title_tokens": title_tokens,
        "body_tokens": body_tokens,
        "title_split": split_tokens(title_tokens),
        "body_split": split_tokens(body_tokens),
        "search_tokens_total": len(search_tokens),
        "search_token_counts": [
            {"token": token, "count": count, "kind": "ascii" if token.isascii() else "non_ascii"}
            for token, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ],
    }


class Client(BaseClient):
    WRITE_BATCH_SIZE = 500
    TOKENIZE_CHUNK_SIZE = 500

    def __init__(self, db_path: str, language: str | None = None, create: bool = False) -> None:
        self.db_path = str(Path(db_path))
        self.db = DuckDBManager(self.db_path, create=create)
        self.language = language or self.db.get_metadata("default_language") or DEFAULT_LANGUAGE
        self.repository = DocumentRepository(self.db)
        self.analyzers = build_analyzers()
        self.search_service = SearchService(self.repository, self.analyzers)
        analyzer_name = type(self.analyzers.get(self.language, self.analyzers[DEFAULT_LANGUAGE])).__name__
        self._ensure_language_available(self.language)
        self.db.executemany(
            "INSERT OR REPLACE INTO app_metadata (key, value) VALUES (?, ?)",
            metadata_rows(package_version(), analyzer_name, self.language),
        )

    def _ensure_language_available(self, language: str | None) -> None:
        ensure_language_available(self.analyzers, language)

    def _analyzer_for(self, language: str | None) -> Analyzer:
        resolved_language = language or self.language
        self._ensure_language_available(resolved_language)
        return self.analyzers.get(resolved_language, self.analyzers[DEFAULT_LANGUAGE])

    def add(
        self,
        id: str,
        title: str,
        body: str,
        reindex: bool = False,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_uri: str | None = None,
        parent_id: str | None = None,
        chunk_id: str | None = None,
        chunk_index: int = 0,
        heading_path: str | None = None,
    ) -> None:
        """Add one document. Call `reindex()` or pass `reindex=True` to make it searchable."""
        metadata = metadata or {}
        resolved_language = language or self.language
        analyzer = self._analyzer_for(resolved_language)
        tt = analyzer.tokenize(title)
        bt = analyzer.tokenize(body)
        stored = StoredDocument(
            id=id,
            parent_id=parent_id,
            chunk_id=chunk_id,
            chunk_index=chunk_index,
            title=title,
            heading_path=heading_path,
            body=body,
            language=resolved_language,
            title_tokens=" ".join(tt),
            body_tokens=" ".join(bt),
            search_tokens=analyzer.build_search_tokens_from_tokens(tt, bt),
            metadata_json=json.dumps(metadata, ensure_ascii=False),
            source_uri=source_uri,
            content_hash=compute_hash(title, body, metadata),
            document_length=len(body),
        )
        self.repository.upsert_documents([stored])
        if reindex:
            self.repository.reindex()

    def add_document(
        self,
        id: str,
        title: str,
        body: str,
        reindex: bool = False,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_uri: str | None = None,
        parent_id: str | None = None,
        chunk_id: str | None = None,
        chunk_index: int = 0,
        heading_path: str | None = None,
    ) -> None:
        self.add(
            id=id,
            title=title,
            body=body,
            reindex=reindex,
            language=language,
            metadata=metadata,
            source_uri=source_uri,
            parent_id=parent_id,
            chunk_id=chunk_id,
            chunk_index=chunk_index,
            heading_path=heading_path,
        )

    def _tokenize_doc(self, doc: dict[str, Any]) -> StoredDocument:
        metadata = doc.get("metadata") or {}
        language = doc.get("language", self.language)
        analyzer = self._analyzer_for(language)
        title = doc.get("title", "")
        body = doc["body"]
        tt = analyzer.tokenize(title)
        bt = analyzer.tokenize(body)
        return StoredDocument(
            id=doc["id"],
            parent_id=doc.get("parent_id"),
            chunk_id=doc.get("chunk_id"),
            chunk_index=doc.get("chunk_index", 0),
            title=title,
            heading_path=doc.get("heading_path"),
            body=body,
            language=language,
            title_tokens=" ".join(tt),
            body_tokens=" ".join(bt),
            search_tokens=analyzer.build_search_tokens_from_tokens(tt, bt),
            metadata_json=json.dumps(metadata, ensure_ascii=False),
            source_uri=doc.get("source_uri"),
            content_hash=compute_hash(title, body, metadata),
            document_length=len(body),
        )

    def add_documents(
        self,
        documents: list[dict[str, Any]],
        reindex: bool = False,
        progress: bool = False,
    ) -> int:
        """Bulk add documents. Call `reindex()` or pass `reindex=True` to make them searchable."""
        workers = max(1, os.cpu_count() or 1)
        count = 0
        parse_progress = None
        write_progress = None
        if progress:
            from tqdm import tqdm

            parse_progress = tqdm(total=len(documents), desc="Parsing documents", unit="doc")
            total_write_batches = (len(documents) + self.WRITE_BATCH_SIZE - 1) // self.WRITE_BATCH_SIZE
            write_progress = tqdm(total=total_write_batches, desc="Writing documents", unit="batch")
        try:
            for chunk_start in range(0, len(documents), self.TOKENIZE_CHUNK_SIZE):
                chunk = documents[chunk_start : chunk_start + self.TOKENIZE_CHUNK_SIZE]
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    stored_documents = list(pool.map(self._tokenize_doc, chunk))
                if parse_progress is not None:
                    parse_progress.update(len(chunk))
                for start in range(0, len(stored_documents), self.WRITE_BATCH_SIZE):
                    batch = stored_documents[start : start + self.WRITE_BATCH_SIZE]
                    count += self.repository.upsert_documents(batch)
                    if write_progress is not None:
                        write_progress.update(1)
        finally:
            if parse_progress is not None:
                parse_progress.close()
            if write_progress is not None:
                write_progress.close()
        if reindex:
            self.reindex(progress=progress)
        return count

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        document = self.repository.get_document(doc_id)
        if not document:
            return None
        return {
            "id": document.id,
            "title": document.title,
            "body": document.body,
            "language": document.language,
            "metadata": json.loads(document.metadata_json),
            "source_uri": document.source_uri,
            "parent_id": document.parent_id,
            "chunk_id": document.chunk_id,
            "chunk_index": document.chunk_index,
            "heading_path": document.heading_path,
            "deleted_at": document.deleted_at.isoformat() if document.deleted_at else None,
        }

    def delete(self, id: str) -> bool:
        return self.repository.delete_document(id)

    def delete_document(self, doc_id: str) -> bool:
        return self.delete(doc_id)

    def purge_deleted(self) -> int:
        return self.repository.purge_deleted()

    def search(self, query: str | SearchQuery, **kwargs: Any) -> SearchResponse:
        if isinstance(query, SearchQuery):
            request = query if query.language is not None else query.model_copy(update={"language": self.language})
        else:
            request = SearchQuery(query=query, language=kwargs.pop("language", self.language), **kwargs)
        return self.search_service.search(request)

    def stats(self) -> dict[str, Any]:
        return self.repository.stats()

    def list_documents(self, language: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        documents = self.repository.list_documents(language=language, limit=limit)
        return [
            {
                "id": document.id,
                "title": document.title,
                "language": document.language,
                "source_uri": document.source_uri,
                "body_preview": document.body[:160],
                "updated_at": document.updated_at.isoformat() if document.updated_at else None,
            }
            for document in documents
        ]

    def reindex(self, progress: bool = False) -> None:
        started_at = perf_counter()
        if progress:
            print("Rebuilding FTS index...")
        self.repository.reindex()
        if progress:
            elapsed = perf_counter() - started_at
            print(f"Rebuilt FTS index in {elapsed:.1f}s")

    def reanalyze(self, progress: bool = False) -> int:
        started_at = perf_counter()
        if progress:
            print("Reanalyzing stored documents...")
        count = self.repository.reanalyze(self.analyzers, progress=progress)
        if progress:
            elapsed = perf_counter() - started_at
            print(f"Reanalyzed {count} documents in {elapsed:.1f}s")
        return count

    def optimize(self) -> None:
        self.repository.optimize()

    def _collect_paths(self, base: Path, pattern: str | None) -> list[Path]:
        if pattern is None:
            candidates = base.rglob("*")
        elif any(token in pattern for token in ("/", "\\", "**")):
            candidates = base.glob(pattern)
        else:
            candidates = base.rglob(pattern)
        return sorted(file_path for file_path in candidates if file_path.is_file())

    def add_path(
        self,
        path: str,
        glob: str | None = None,
        language: str | None = None,
        progress: bool = False,
    ) -> int:
        base = Path(path)
        if not base.exists():
            raise FileNotFoundError(f"path not found: {base}")
        if not base.is_dir():
            raise NotADirectoryError(f"path is not a directory: {base}")
        file_paths = self._collect_paths(base, glob)
        documents: list[dict[str, Any]] = []
        iterator: Iterable[Path] = file_paths
        if progress:
            from tqdm import tqdm

            iterator = tqdm(file_paths, desc="Reading files", unit="file")
        for file_path in iterator:
            try:
                body = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            doc_id = str(file_path.relative_to(base))
            documents.append(
                {
                    "id": doc_id,
                    "title": file_path.stem,
                    "body": body,
                    "language": language or self.language,
                    "metadata": {"source": "filesystem", "path": str(file_path)},
                    "source_uri": str(file_path),
                }
            )
        return self.add_documents(documents, progress=progress)

    def close(self) -> None:
        self.db.close()
