"""Embedded, incrementally updated Tantivy index."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import struct
import unicodedata
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Generator,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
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
from roughsearch.passages import Split, chunks
from roughsearch.retrieval import Recency, select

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
    content: str = field(default="", repr=False)
    content_offset: int = 0
    lines_skipped: int = 0

    @property
    def path(self) -> str | None:
        value = self.metadata.get("_rs_path")
        return value if isinstance(value, str) else None

    @property
    def start(self) -> int:
        """Character offset of content in the source, including any budget crop."""
        base = self.metadata.get("_rs_start")
        return (base if isinstance(base, int) else 0) + self.content_offset

    @property
    def end(self) -> int:
        return self.start + len(self.content)

    @property
    def line_start(self) -> int | None:
        line = self.metadata.get("_rs_line")
        return line + self.lines_skipped if isinstance(line, int) else None

    @property
    def line_end(self) -> int | None:
        line = self.line_start
        return (
            line + self.content.removesuffix("\n").count("\n")
            if line is not None
            else None
        )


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
    except ValueError, struct.error:
        pass
    raise ValueError("invalid cursor or changed search parameters")


def _sort(sort_by: str | None, descending: bool) -> tuple[str, bool] | None:
    if type(descending) is not bool:
        raise TypeError("descending must be a boolean")
    if sort_by is None:
        if not descending:
            raise ValueError("ascending order requires sort_by")
        return None
    return field_prefix(sort_by), descending


def _batches[T](rows: Iterator[T], size: int | None) -> Iterator[list[T]]:
    if size is None:
        if batch := list(rows):
            yield batch
        return
    if type(size) is not int or size < 1:
        raise ValueError("batch_size must be a positive integer or None")
    while batch := list(islice(rows, size)):
        yield batch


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


def _user_metadata(metadata: Metadata | None) -> tuple[list[str], list[str]]:
    if isinstance(metadata, Mapping) and any(
        isinstance(k, str) and k.startswith("_rs_") for k in metadata
    ):
        raise ValueError("_rs_ metadata keys are reserved for source passages")
    return metadata_terms(metadata)


def _row(document: Document) -> Row:
    if not isinstance(document, (tuple, list)) or len(document) not in (2, 3, 4, 5):
        raise ValueError("expected (id, body) or (id, title, body[, metadata[, tags]])")
    if len(document) == 2:
        return _key(document[0]), "", document[1], "", [], []
    meta = document[3] if len(document) >= 4 else None
    tags = _tags(document[4]) if len(document) == 5 else ""
    return _key(document[0]), document[1], document[2], tags, *_user_metadata(meta)


def _hit(row: NativeHit) -> Hit:
    key, score, title, tags, snippet, meta, reasons, body = row
    return Hit(
        _decode(key),
        score,
        title,
        snippet,
        dict(map(json.loads, meta)),
        tuple(tags.split("\n")) if tags else (),
        tuple(Match(*m) for m in reasons),
        body,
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
            [(_key(id), title, body, _tags(tags), *_user_metadata(metadata))]
        )

    upsert = add

    def add_file(
        self,
        path: PathArg,
        *,
        encoding: str = "utf-8",
        split: Split | None = None,
        max_chars: int = 1200,
        overlap: int = 0,
        metadata: Metadata | None = None,
    ) -> int:
        """Replace the passages for this file. Only read the file at ingestion."""
        file = Path(path)
        if split is None:
            split = (
                "markdown"
                if file.suffix.lower() in (".md", ".markdown")
                else "paragraph"
            )
        return self._add_passages(
            str(file),
            file.read_text(encoding=encoding),
            split=split,
            max_chars=max_chars,
            overlap=overlap,
            metadata=metadata,
            tags=str(file).replace("\n", " ").replace("\r", " "),
        )

    def add_text(
        self,
        path: str,
        text: str,
        *,
        split: Split = "paragraph",
        max_chars: int = 1200,
        overlap: int = 0,
        metadata: Metadata | None = None,
    ) -> int:
        """Atomically replace a named text. Empty input removes its old passages."""
        return self._add_passages(
            path,
            text,
            split=split,
            max_chars=max_chars,
            overlap=overlap,
            metadata=metadata,
            tags="",
        )

    def _add_passages(
        self,
        path: str,
        text: str,
        *,
        split: Split,
        max_chars: int,
        overlap: int,
        metadata: Metadata | None,
        tags: str,
    ) -> int:
        if not isinstance(path, str) or not path:
            raise ValueError("expected a nonempty source path")
        if metadata and any(k.startswith("_rs_") for k in metadata):
            raise ValueError("_rs_ metadata keys are reserved")
        parts = chunks(text, split=split, max_chars=max_chars, overlap=overlap)
        digest = hashlib.sha256(
            json.dumps(
                [path, text, split, max_chars, overlap], ensure_ascii=False
            ).encode()
        ).hexdigest()
        prefix = f"rs:{digest}:"
        rows = []
        for n, part in enumerate(parts):
            info = dict(metadata or {})
            info.update(
                _rs_path=path,
                _rs_line=part.line_start,
                _rs_start=part.start,
                _rs_chunk=n,
                _rs_count=len(parts),
            )
            rows.append(
                (
                    _key(prefix + str(n)),
                    part.heading,
                    part.content,
                    tags,
                    *metadata_terms(info),
                )
            )
        source = metadata_terms({"_rs_path": path})[0][0]
        self._writer.replace_source(source, rows)
        return len(rows)

    def context(self, hit: Hit, *, before: int = 1, after: int = 1) -> list[str]:
        """Fetch original chunks in order, including the complete matching chunk."""
        if any(type(n) is not int or n < 0 for n in (before, after)):
            raise ValueError("invalid context size")
        n = hit.metadata.get("_rs_chunk")
        count = hit.metadata.get("_rs_count")
        if (
            not isinstance(hit.id, str)
            or not isinstance(n, int)
            or not isinstance(count, int)
            or not hit.path
        ):
            raise ValueError("expected a passage hit")
        prefix = hit.id.rsplit(":", 1)[0]
        return self._native.bodies(
            [
                _key(f"{prefix}:{i}")
                for i in range(max(0, n - before), min(count, n + after + 1))
            ]
        )

    def upsert_many(
        self, documents: Iterable[Document], *, batch_size: int | None = 1000
    ) -> None:
        """Commit bounded batches. Use batch_size=None for one atomic write."""
        writer = self._writer
        for batch in _batches(map(_row, documents), batch_size):
            writer.upsert_many(batch)

    def delete_many(
        self, ids: Iterable[DocumentId], *, batch_size: int | None = 1000
    ) -> None:
        """Remove IDs in bounded commits. Missing and repeated IDs are harmless."""
        if isinstance(ids, (str, bytes)):
            raise TypeError("ids must be an iterable of document IDs")
        writer = self._writer
        for batch in _batches(map(_key, ids), batch_size):
            writer.delete_many(batch)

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
        self._writer.delete_many([_key(id)])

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
        query: str | None,
        mode: SearchMode,
        filters: Filters | None,
        fuzzy: bool,
        source: str | None = None,
        *,
        sort: tuple[str, bool] | None = None,
    ) -> NativeQuery:
        return NativeQuery(
            query, mode, fuzzy, filter_terms(filters), self._synonyms, source, sort
        )

    def _hits(self, request: NativeQuery, limit: int, offset: int) -> list[Hit]:
        return list(map(_hit, self._native.search(request, limit, offset)))

    def search(
        self,
        query: str | None,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode | Literal["auto"] = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
        sort_by: str | None = None,
        descending: bool = True,
        max_chars: int | None = None,
        diversify: bool = False,
        recency: Recency | None = None,
        importance: str | None = None,
        candidates: int = 100,
    ) -> list[Hit]:
        """Search passages or documents. max_chars limits total raw content.
        Pass None with filters to skip text matching.
        Auto fills the requested window with progressively broader matches.
        Optional ranking adjustments operate on a bounded candidate pool.
        """
        if query is None and mode == "auto":
            mode = "prefix"
        if max_chars is not None and (type(max_chars) is not int or max_chars < 0):
            raise ValueError("max_chars must be nonnegative")
        rerank = diversify or recency is not None or importance is not None
        sort = _sort(sort_by, descending)
        if sort and (mode == "auto" or rerank):
            raise ValueError("sort_by cannot be combined with auto or reranking")
        if not rerank and mode != "auto" and max_chars is None:
            return self._hits(
                self._query(query, mode, filters, fuzzy, sort=sort), limit, offset
            )
        if any(type(n) is not int or n < 0 for n in (limit, offset, candidates)):
            raise ValueError("expected nonnegative limit, offset and candidates")
        if not limit or max_chars == 0:
            return []
        size = max(limit + offset, candidates if rerank else 0)
        if mode == "auto":
            assert query is not None
            ranked = self._auto_hits(query, size, filters, fuzzy, candidates)
            hits = [hit for hit in ranked.values() if hit is not None]
        else:
            hits = self._hits(
                self._query(query, mode, filters, fuzzy, sort=sort), size, 0
            )
        return select(
            hits,
            limit=limit,
            offset=offset,
            max_chars=max_chars,
            diversify=diversify,
            recency=recency,
            importance=importance,
        )

    async def search_stream(
        self,
        queries: AsyncIterable[str],
        limit: int = 10,
        *,
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> AsyncIterator[tuple[str, list[Hit]]]:
        """Run incremental prefix searches off the event loop, keeping only the latest input."""
        import asyncio

        pending: asyncio.Queue[str] = asyncio.Queue(maxsize=1)

        async def receive() -> None:
            previous = None
            try:
                async for text in queries:
                    if not isinstance(text, str):
                        raise TypeError("expected a string query")
                    if text == previous:
                        continue
                    previous = text
                    if pending.full():
                        pending.get_nowait()
                    pending.put_nowait(text)
            finally:
                pending.shutdown()

        producer = asyncio.create_task(receive())
        try:
            while True:
                try:
                    query = await pending.get()
                except asyncio.QueueShutDown:
                    await producer
                    return
                if producer.done():
                    await producer
                hits = (
                    await asyncio.to_thread(
                        self.search, query, limit, filters=filters, fuzzy=fuzzy
                    )
                    if query.strip()
                    else []
                )
                if pending.empty():
                    yield query, hits
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)

    def _auto_hits(
        self,
        query: str,
        size: int,
        filters: Filters | None,
        fuzzy: bool,
        candidates: int,
        *,
        ids_only: bool = False,
    ) -> dict[DocumentId, Hit | None]:
        hits: dict[DocumentId, Hit | None] = {}
        positive = [w for w in query.split() if not w.startswith("-")]
        stages: list[tuple[SearchMode, bool]] = [("phrase", False), ("prefix", False)]
        if fuzzy or any(len(w) >= 5 for w in positive):
            stages.append(("prefix", True))
        stages.append(("natural", False))
        prefer = None
        if len(positive) == 1 and len(positive[0]) >= 2 and not positive[0].isascii():
            prefer = (positive[0], max(size, candidates))
        for stage, typos in stages:
            natural = stage == "natural"
            if natural and len(self.analyzer.keywords(" ".join(positive), limit=2)) < 2:
                break
            request = self._query(query, stage, filters, typos)
            literal = None if typos or natural else prefer
            if ids_only and not natural:
                for key in self._native.search_ids(request, size, 0, literal):
                    hits.setdefault(_decode(key), None)
                    if len(hits) == size:
                        return hits
                continue
            pool = max(size, candidates) if natural else size
            for row in self._native.search(request, pool, 0, literal):
                hit = _hit(row)
                # Don't satisfy an unrelated question with one generic word.
                if natural and len({m.term for m in hit.matches}) < 2:
                    continue
                hits.setdefault(hit.id, hit)
                if len(hits) == size:
                    return hits
        # A complete kana reading can identify a kanji whose pronunciation
        # changes in a compound. Never choose between competing completions.
        if (
            0 < len(hits) < size
            and len(query) >= 2
            and all("ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヶ" or c == "ー" for c in query)
        ):
            options = self.suggest(query, limit=2, filters=filters)
            if (
                len(options) == 1
                and len(options[0]) == 1
                and "一" <= options[0] <= "鿿"
            ):
                term = options[0]
                if self.analyzer.reading(term) == self.analyzer.reading(query):
                    for hit in self._hits(
                        self._query(term, "prefix", filters, False), size, 0
                    ):
                        if any(m.text == term for m in hit.matches):
                            hits.setdefault(hit.id, hit)
                            if len(hits) == size:
                                break
        return hits

    def search_page(
        self,
        query: str | None,
        limit: int = 20,
        *,
        cursor: str | None = None,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
        sort_by: str | None = None,
        descending: bool = True,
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
        sort = _sort(sort_by, descending)
        request = NativeQuery(query, mode, fuzzy, encoded, self._synonyms, None, sort)
        scope = json.dumps(
            [
                query,
                mode,
                fuzzy,
                encoded,
                group,
                sort,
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
        query: str | None,
        limit: int = 20,
        *,
        offset: int = 0,
        mode: SearchMode | Literal["auto"] = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
        sort_by: str | None = None,
        descending: bool = True,
    ) -> list[DocumentId]:
        """Return matching IDs without loading stored documents."""
        if query is None and mode == "auto":
            mode = "prefix"
        sort = _sort(sort_by, descending)
        if mode == "auto":
            if sort:
                raise ValueError("sort_by cannot be combined with auto")
            if any(type(n) is not int or n < 0 for n in (limit, offset)):
                raise ValueError("expected nonnegative limit and offset")
            if not limit:
                return []
            assert query is not None
            ranked = self._auto_hits(
                query, limit + offset, filters, fuzzy, 100, ids_only=True
            )
            return list(ranked)[offset:]
        request = self._query(query, mode, filters, fuzzy, sort=sort)
        return [_decode(key) for key in self._native.search_ids(request, limit, offset)]

    def scan(
        self,
        query: str | None,
        *,
        batch_size: int = 256,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> Generator[Hit]:
        """Stream matching hits in index order from a snapshot taken on first iteration."""
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        native = self._native
        scan = native.scan(self._query(query, mode, filters, fuzzy), False)
        while rows := scan.hits(native, batch_size):
            yield from map(_hit, rows)

    def scan_ids(
        self,
        query: str | None,
        *,
        batch_size: int = 256,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> Generator[DocumentId]:
        """Stream matching IDs in index order from a snapshot taken on first iteration."""
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        native = self._native
        scan = native.scan(self._query(query, mode, filters, fuzzy), True)
        while rows := scan.ids(batch_size):
            yield from map(_decode, rows)

    def count(
        self,
        query: str | None,
        *,
        mode: SearchMode = "prefix",
        filters: Filters | None = None,
        fuzzy: bool = False,
    ) -> int:
        """Count all matches, independent of pagination."""
        return self._native.count(self._query(query, mode, filters, fuzzy))

    def explain(
        self,
        query: str | None,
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
        query: str | None,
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
