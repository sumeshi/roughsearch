from os import PathLike

from .metadata import EncodedFilters

class NativeAnalyzer:
    def __init__(
        self,
        dictionary: str,
        format: str,
        entries: list[tuple[str, str, str]],
        compiled: PathLike[str] | None,
    ) -> None: ...
    def analyze(
        self, text: str, mode: str
    ) -> list[tuple[str, str, str, str, str, str, str, int, int]]: ...
    def render(self, text: str, mode: str, roman: bool) -> str: ...
    def keywords(self, text: str, limit: int) -> list[str]: ...

type Cursor = tuple[int, float, int, int]
type Row = tuple[str, str, str, str, list[str], list[str]]
type Reason = tuple[str, str, str, str, int, int, float]
type NativeHit = tuple[str, float, str, str, str, list[str], list[Reason], str]

class NativeExtractor:
    def __init__(
        self,
        analyzer: NativeAnalyzer,
        entries: list[tuple[str, str]],
        variants: bool,
        readings: bool,
    ) -> None: ...
    def matches(self, text: str) -> list[Reason]: ...

class NativeQuery:
    def __init__(
        self,
        text: str | None,
        mode: str,
        fuzzy: bool,
        filters: EncodedFilters,
        synonyms: dict[str, list[str]],
        source: str | None,
        sort: tuple[str, bool] | None = None,
    ) -> None: ...

class Scan:
    def ids(self, size: int) -> list[str]: ...
    def hits(self, index: NativeIndex, size: int) -> list[NativeHit]: ...

class NativeIndex:
    def scan(self, request: NativeQuery, ids_only: bool) -> Scan: ...
    def __init__(
        self,
        analyzer: NativeAnalyzer,
        path: str | PathLike[str] | None,
        read_only: bool,
        variants: bool,
        weights: tuple[float, float, float],
    ) -> None: ...
    def sync(
        self, rows: list[Row], deleted_ids: list[str], prune: bool
    ) -> tuple[int, int, int, int]: ...
    def stats(self) -> tuple[int, int, int, int]: ...
    def search_page(
        self,
        request: NativeQuery,
        limit: int,
        facets: list[str],
        group_by: str | None,
        cursor: Cursor | None,
    ) -> tuple[int, int, list[NativeHit], dict[str, int], Cursor | None]: ...
    def replace_source(self, source: str, rows: list[Row]) -> None: ...
    def bodies(self, ids: list[str]) -> list[str]: ...
    def upsert_many(self, rows: list[Row]) -> None: ...
    def delete_many(self, ids: list[str]) -> None: ...
    def reload(self) -> None: ...
    def search(
        self, request: NativeQuery, limit: int, offset: int, prefer: tuple[str, int] | None = None
    ) -> list[NativeHit]: ...
    def search_ids(
        self, request: NativeQuery, limit: int, offset: int, prefer: tuple[str, int] | None = None
    ) -> list[str]: ...
    def count(self, request: NativeQuery) -> int: ...
    def explain(
        self, request: NativeQuery, id: str
    ) -> tuple[float, list[Reason]] | None: ...
    def cooccurrences(
        self, request: NativeQuery, limit: int
    ) -> list[tuple[str, int]]: ...
    def suggest(
        self, prefix: str, limit: int, filters: EncodedFilters
    ) -> list[str]: ...

class NativeMatcher:
    def __init__(
        self, analyzer: NativeAnalyzer, request: NativeQuery, variants: bool
    ) -> None: ...
    def score(self, text: str) -> float: ...
    def matches(self, text: str) -> list[Reason]: ...
    def highlight(self, text: str) -> str: ...
