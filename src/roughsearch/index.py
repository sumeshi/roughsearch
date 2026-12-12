"""Embedded, incrementally updated Tantivy index."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import struct
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import TYPE_CHECKING, Literal, Self

from roughsearch._native import NativeIndex, NativeQuery
from roughsearch.analysis import Analyzer, Dictionary, PathArg
from roughsearch.metadata import (
    Filters,
    Metadata,
    Scalar,
    field_prefix,
    filter_terms,
    metadata_terms,
)

if TYPE_CHECKING:
    from roughsearch._native import Cursor, NativeHit, Row

DocumentId = str | int
Document = (
    tuple[DocumentId, str]
    | tuple[DocumentId, str, str]
    | tuple[DocumentId, str, str, Metadata]
    | tuple[DocumentId, str, str, Metadata, Sequence[str]]
)
SearchMode = Literal["prefix", "all", "any", "natural", "phrase"]


@dataclass(frozen=True, slots=True)
class Hit:
    id: DocumentId
    score: float
    title: str
    snippet: str
    metadata: dict[str, Scalar] = field(default_factory=dict, hash=False)
    tags: tuple[str, ...] = ()
    matches: tuple[Match, ...] = ()


@dataclass(frozen=True, slots=True)
class Match:
    """One text span. Score is the weight of its match kind, before ranking."""

    field: str
    kind: str
    term: str
    text: str
    start: int
    end: int
    score: float


@dataclass(frozen=True, slots=True)
class Explanation:
    id: DocumentId
    score: float
    matches: tuple[Match, ...]


@dataclass(frozen=True, slots=True)
class Page:
    total: int
    group_count: int
    hits: list[Hit]
    facets: dict[str, dict[Scalar, int]]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class SyncResult:
    added: int
    updated: int
    unchanged: int
    deleted: int


@dataclass(frozen=True, slots=True)
class IndexStats:
    documents: int
    vocabulary: int
    segments: int
    size_bytes: int


def _cursor(payload: bytes, scope: bytes) -> str:
    checksum = hashlib.blake2s(scope + payload, digest_size=12).digest()
    return base64.urlsafe_b64encode(payload + checksum).decode("ascii")


def _resume(cursor: str, scope: bytes) -> Cursor:
    try:
        payload = base64.urlsafe_b64decode(cursor)[:-12]
        if _cursor(payload, scope) == cursor:
            version, score, segment, doc = struct.unpack(">QfII", payload)
            return version, score, segment, doc
    except (ValueError, struct.error):
        pass
    raise ValueError("invalid cursor or changed search parameters")


def _key(id: DocumentId) -> str:
    if type(id) is int:
        return f"i{id}"
    if not isinstance(id, str):
        raise TypeError("document id must be a string or an integer")
    if not id:
        raise ValueError("document id cannot be empty")
    return "s" + id


def _decode(key: str) -> DocumentId:
    return int(key[1:]) if key.startswith("i") else key[1:]


def _tags(tags: Sequence[str]) -> str:
    if (
        isinstance(tags, str)
        or not isinstance(tags, Sequence)
        or any(not isinstance(t, str) or not t.strip() or "\n" in t for t in tags)
    ):
        raise ValueError("tags must be a sequence of single-line, non-empty strings")
    return "\n".join(tags)


def _row(document: Document) -> Row:
    if not isinstance(document, (tuple, list)) or len(document) not in (2, 3, 4, 5):
        raise ValueError("expected (id, body) or (id, title, body[, metadata[, tags]])")
    if len(document) == 2:
        return _key(document[0]), "", document[1], "", [], []
    meta = document[3] if len(document) >= 4 else None
    tags = _tags(document[4]) if len(document) == 5 else ""
    return _key(document[0]), document[1], document[2], tags, *metadata_terms(meta)


def _hit(row: NativeHit) -> Hit:
    key, score, title, tags, snippet, meta, reasons = row
    return Hit(
        _decode(key),
        score,
        title,
        snippet,
        dict(map(json.loads, meta)),
        tuple(tags.split("\n")) if tags else (),
        tuple(Match(*m) for m in reasons),
    )


class Index:
    """Use memory or a persistent directory. Readers see a snapshot until reload()."""

    def __init__(
        self,
        path: PathArg | None = None,
        *,
        read_only: bool = False,
        dictionary: Dictionary = "auto",
        user_dict: PathArg | None = None,
        variants: bool = True,
        weights: Mapping[str, float] | None = None,
    ) -> None:
        defaults = {"title": 1.2, "body": 1.0, "tags": 1.1}
        if weights is not None:
            if set(weights) - defaults.keys() or any(
                type(v) not in (int, float) or not math.isfinite(v) or not 0 < v <= 1000
                for v in weights.values()
            ):
                raise ValueError(
                    "weights for title, body and tags must be in (0, 1000]"
                )
            defaults.update(weights)
        self._weights = (defaults["title"], defaults["body"], defaults["tags"])
        self._variants = variants
        self.analyzer = Analyzer(dictionary=dictionary, user_dict=user_dict)
        self._index: NativeIndex | None = NativeIndex(
            self.analyzer._native, path, read_only, variants, self._weights
        )
        self._read_only = read_only
        self._synonyms: dict[str, list[str]] = {}

    @property
    def _native(self) -> NativeIndex:
        if self._index is None:
            raise ValueError("index is closed")
        return self._index

    @property
    def _writer(self) -> NativeIndex:
        if self._read_only:
            raise ValueError("index is read-only")
        return self._native

    def reload(self) -> None:
        """Refresh the snapshot after another process commits."""
        self._native.reload()

    def add(
        self,
        id: DocumentId,
        body: str,
        *,
        title: str = "",
        metadata: Metadata | None = None,
        tags: Sequence[str] = (),
    ) -> None:
        """Insert or replace one complete document, including its metadata."""
        self._writer.upsert_many(
            [(_key(id), title, body, _tags(tags), *metadata_terms(metadata))]
        )

    upsert = add

    def upsert_many(
        self, documents: Iterable[Document], *, batch_size: int | None = 1000
    ) -> None:
        """Commit bounded batches. Use batch_size=None for one atomic write."""
        writer = self._writer
        if batch_size is None:
            writer.upsert_many([_row(doc) for doc in documents])
            return
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer or None")
        rows = map(_row, documents)
        while batch := list(islice(rows, batch_size)):
            writer.upsert_many(batch)

    def sync(
        self,
        documents: Iterable[Document],
        *,
        deleted_ids: Iterable[DocumentId] = (),
        prune: bool = False,
    ) -> SyncResult:
        """Apply a delta in one commit. Only prune=True treats documents as a full snapshot."""
        if type(prune) is not bool:
            raise TypeError("prune must be a boolean")
        if isinstance(deleted_ids, (str, bytes)):
            raise TypeError("deleted_ids must be an iterable of document IDs")
        return SyncResult(
            *self._writer.sync(
                [_row(doc) for doc in documents], [_key(i) for i in deleted_ids], prune
            )
        )

    def stats(self) -> IndexStats:
        """Count live documents and distinct indexed words, and measure segment bytes."""
        return IndexStats(*self._native.stats())

    def delete(self, id: DocumentId) -> None:
        """Remove a document if present."""
        self._writer.delete(_key(id))

    def synonyms(self, mapping: Mapping[str, Sequence[str]]) -> None:
        """Replace this instance's one-way query expansions. Pass {} to clear."""
        aliases = {}
        for word, alternatives in mapping.items():
            if not isinstance(word, str) or not word or any(c.isspace() for c in word):
                raise ValueError("synonym keys must be single terms")
            if isinstance(alternatives, str) or not isinstance(alternatives, Sequence):
                raise TypeError("synonyms must be a sequence of strings")
            if any(not isinstance(s, str) or not s.strip() for s in alternatives):
                raise ValueError("synonyms must be non-empty strings")
            aliases[unicodedata.normalize("NFKC", word).lower()] = list(
                dict.fromkeys(alternatives)
            )
        self._synonyms = aliases

    def _query(
        self,
        query: str,
        mode: SearchMode,
        filters: Filters | None,
        fuzzy: bool,
        source: str | None = None,
    ) -> NativeQuery:
        return NativeQuery(
            query, mode, fuzzy, filter_terms(filters), self._synonyms, source
        )

    def _hits(self, request: NativeQuery, limit: int, offset: int) -> list[Hit]:
        return list(map(_hit, self._native.search(request, limit, offset)))

    def search(
        self,
        query: str,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> list[Hit]:
        """Rank matching documents with HTML-escaped, highlighted snippets.

        By default the final word is a prefix. Use all, any, natural or
        phrase for submitted queries. Filters apply before pagination.
        """
        return self._hits(self._query(query, mode, filters, fuzzy), limit, offset)

    def search_page(
        self,
        query: str,
        limit: int = 20,
        *,
        cursor: str | None = None,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
        facets: Sequence[str] = (),
        group_by: str | None = None,
    ) -> Page:
        """Count matching documents and facet values before grouping and pagination."""
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer")
        if isinstance(facets, str) or not isinstance(facets, Sequence):
            raise TypeError("facets must be a sequence of metadata keys")
        keys = [field_prefix(k) for k in facets]
        group = field_prefix(group_by) if group_by is not None else None
        encoded = filter_terms(filters)
        request = NativeQuery(query, mode, fuzzy, encoded, self._synonyms, None)
        scope = json.dumps(
            [
                query,
                mode,
                fuzzy,
                encoded,
                group,
                self._weights,
                self._variants,
                self._synonyms,
            ],
            sort_keys=True,
        ).encode()
        after = _resume(cursor, scope) if cursor is not None else None
        total, distinct, rows, buckets, next_key = self._native.search_page(
            request, limit, keys, group, after
        )
        counts: dict[str, dict[Scalar, int]] = {key: {} for key in facets}
        for encoded_key, frequency in sorted(
            buckets.items(), key=lambda item: (-item[1], item[0])
        ):
            name, value = json.loads(encoded_key)
            counts[name][value] = counts[name].get(value, 0) + frequency
        token = _cursor(struct.pack(">QfII", *next_key), scope) if next_key else None
        return Page(total, distinct, list(map(_hit, rows)), counts, token)

    def search_ids(
        self,
        query: str,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> list[DocumentId]:
        """Return matching IDs without loading stored documents."""
        request = self._query(query, mode, filters, fuzzy)
        return [_decode(key) for key in self._native.search_ids(request, limit, offset)]

    def count(
        self,
        query: str,
        *,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> int:
        """Count all matches, independent of pagination."""
        return self._native.count(self._query(query, mode, filters, fuzzy))

    def explain(
        self,
        query: str,
        id: DocumentId,
        *,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> Explanation | None:
        """Return the score and matched phrases for a hit, or None."""
        result = self._native.explain(
            self._query(query, mode, filters, fuzzy), _key(id)
        )
        if result is None:
            return None
        score, reasons = result
        return Explanation(id, score, tuple(Match(*r) for r in reasons))

    def suggest(
        self, prefix: str, limit: int = 10, *, filters: Filters | None = None
    ) -> list[str]:
        """Complete one word, kana reading or romaji prefix by document frequency."""
        if limit < 0:
            raise ValueError("limit must be non-negative")
        return self._native.suggest(prefix, limit, filter_terms(filters))

    def cooccurrences(
        self,
        query: str,
        limit: int = 10,
        *,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> list[tuple[str, int]]:
        """Count keywords in all matching documents, excluding matched spans.

        A keyword contributes at most once per document across title, body
        and tags. Order by descending document count, then normalized term.
        """
        if limit < 0:
            raise ValueError("limit must be non-negative")
        return self._native.cooccurrences(
            self._query(query, mode, filters, fuzzy), limit
        )

    def similar(
        self,
        document_id: DocumentId,
        limit: int = 10,
        *,
        offset: int = 0,
        filters: Filters | None = None,
    ) -> list[Hit]:
        """Rank related documents by weighted shared terms, excluding the source."""
        return self._hits(
            self._query("", "natural", filters, False, _key(document_id)), limit, offset
        )

    def close(self) -> None:
        """Release the reader and any writer lock."""
        self._index = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
