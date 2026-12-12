"""Embedded, incrementally updated Tantivy index."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import Literal, Self

from roughsearch._native import NativeIndex, NativeQuery
from roughsearch.analysis import Analyzer, Dictionary, PathArg

DocumentId = str | int
Scalar = str | int | float | bool | None
Metadata = Mapping[str, Scalar]
Document = (
    tuple[DocumentId, str]
    | tuple[DocumentId, str, str]
    | tuple[DocumentId, str, str, Metadata]
)
SearchMode = Literal["prefix", "all", "any", "natural", "phrase"]
Row = tuple[str, str, str, list[str]]


@dataclass(frozen=True, slots=True)
class Hit:
    id: DocumentId
    score: float
    title: str
    snippet: str
    metadata: dict[str, Scalar] = field(default_factory=dict, hash=False)


@dataclass(frozen=True, slots=True)
class Match:
    field: str
    kind: str
    term: str
    text: str


@dataclass(frozen=True, slots=True)
class Explanation:
    id: DocumentId
    score: float
    matches: tuple[Match, ...]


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


def _metadata(values: Metadata | None) -> list[str]:
    # Each key-value pair is a single exact term, preserving scalar types.
    if values is None:
        return []
    if not isinstance(values, Mapping):
        raise TypeError("metadata and filters must be mappings")
    terms = []
    for key, value in values.items():
        if not isinstance(key, str) or not key:
            raise ValueError("metadata keys must be non-empty strings")
        if value is not None and type(value) not in (str, int, float, bool):
            raise TypeError("metadata values must be JSON scalars")
        terms.append(json.dumps([key, value], ensure_ascii=False, allow_nan=False))
    return terms


def _row(document: Document) -> Row:
    if not isinstance(document, (tuple, list)) or len(document) not in (2, 3, 4):
        raise ValueError(
            "expected (id, body), (id, title, body) or (id, title, body, metadata)"
        )
    if len(document) == 2:
        id, body = document
        return _key(id), "", body, []
    return (
        _key(document[0]),
        document[1],
        document[2],
        _metadata(document[3] if len(document) == 4 else None),
    )


class Index:
    """Use memory or a persistent directory. Readers see a snapshot until reload()."""

    def __init__(
        self,
        path: PathArg | None = None,
        *,
        read_only: bool = False,
        dictionary: Dictionary = "core",
        user_dict: PathArg | None = None,
    ) -> None:
        self.analyzer = Analyzer(dictionary=dictionary, user_dict=user_dict)
        self._index: NativeIndex | None = NativeIndex(
            self.analyzer._native, path, read_only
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
    ) -> None:
        """Insert or replace one complete document, including its metadata."""
        self._writer.upsert_many([(_key(id), title, body, _metadata(metadata))])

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
        filters: Metadata | None,
        fuzzy: bool,
        source: str | None = None,
    ) -> NativeQuery:
        return NativeQuery(
            query, mode, fuzzy, _metadata(filters), self._synonyms, source
        )

    def _hits(self, request: NativeQuery, limit: int, offset: int) -> list[Hit]:
        return [
            Hit(_decode(key), score, title, snippet, dict(map(json.loads, meta)))
            for key, score, title, snippet, meta in self._native.search(
                request, limit, offset
            )
        ]

    def search(
        self,
        query: str,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode = "prefix",
        filters: Metadata | None = None,
        fuzzy: bool = False,
    ) -> list[Hit]:
        """Rank matching documents with HTML-escaped, highlighted snippets.

        By default the final word is a prefix. Use all, any, natural or
        phrase for submitted queries. Filters apply before pagination.
        """
        return self._hits(self._query(query, mode, filters, fuzzy), limit, offset)

    def search_ids(
        self,
        query: str,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode = "prefix",
        filters: Metadata | None = None,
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
        filters: Metadata | None = None,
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
        filters: Metadata | None = None,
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
        self, prefix: str, limit: int = 10, *, filters: Metadata | None = None
    ) -> list[str]:
        """Complete one word, kana reading or romaji prefix by document frequency."""
        if limit < 0:
            raise ValueError("limit must be non-negative")
        return self._native.suggest(prefix, limit, _metadata(filters))

    def similar(
        self,
        document_id: DocumentId,
        limit: int = 10,
        *,
        offset: int = 0,
        filters: Metadata | None = None,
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
