"""Embedded, incrementally updated Tantivy index."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from importlib.resources import files
from os import PathLike
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from roughsearch._native import NativeIndex

DocumentId = str | int
Document = tuple[DocumentId, str] | tuple[DocumentId, str, str]


@dataclass(frozen=True, slots=True)
class Hit:
    id: DocumentId
    score: float
    title: str
    snippet: str


def _key(id: DocumentId) -> str:
    # Tantivy uses a single string field. Keep integer 1 distinct from string "1".
    if type(id) is int:
        return f"i{id}"
    if not isinstance(id, str):
        raise TypeError("document id must be a string or an integer")
    if not id:
        raise ValueError("document id cannot be empty")
    return "s" + id


def _decode(key: str) -> DocumentId:
    return int(key[1:]) if key.startswith("i") else key[1:]


def _row(document: Document) -> tuple[str, str, str]:
    if not isinstance(document, (tuple, list)) or len(document) not in (2, 3):
        raise ValueError("expected (id, body) or (id, title, body)")
    if len(document) == 2:
        id, body = document
        return _key(id), "", body
    id, title, body = document
    return _key(id), title, body


class Index:
    """Create an in-memory index, or open a persistent index directory."""

    def __init__(self, path: str | PathLike[str] | None = None) -> None:
        from roughsearch._native import NativeIndex

        self._index: NativeIndex | None = NativeIndex(
            str(files("sudachipy") / "resources"),
            str(files("sudachidict_full") / "resources" / "system.dic"),
            path,
        )

    @property
    def _native(self) -> NativeIndex:
        if self._index is None:
            raise ValueError("index is closed")
        return self._index

    def add(self, id: DocumentId, body: str, *, title: str = "") -> None:
        """Insert a document or replace the current document with this ID."""
        self._native.upsert_many([(_key(id), title, body)])

    upsert = add

    def upsert_many(self, documents: Iterable[Document]) -> None:
        """Commit (id, body) or (id, title, body) records as one batch."""
        self._native.upsert_many([_row(doc) for doc in documents])

    def delete(self, id: DocumentId) -> None:
        """Remove a document if present."""
        self._native.delete(_key(id))

    def search(self, query: str, limit: int = 20, *, offset: int = 0) -> list[Hit]:
        """Match all words, expanding the final word until a trailing space.

        Results are ranked and include HTML-escaped, highlighted snippets.
        """
        rows = self._native.search(query, limit, offset)
        return [
            Hit(_decode(key), score, title, snippet)
            for key, score, title, snippet in rows
        ]

    def search_ids(
        self, query: str, limit: int = 20, *, offset: int = 0
    ) -> list[DocumentId]:
        """Return only the matching IDs, without fetching document bodies."""
        return [_decode(key) for key in self._native.search_ids(query, limit, offset)]

    def close(self) -> None:
        """Release the index and its writer lock."""
        self._index = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
