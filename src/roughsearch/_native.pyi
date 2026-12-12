from os import PathLike

class NativeAnalyzer:
    def __init__(
        self,
        resources: str,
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

class NativeQuery:
    def __init__(
        self,
        text: str,
        mode: str,
        fuzzy: bool,
        filters: list[str],
        synonyms: dict[str, list[str]],
        source: str | None,
    ) -> None: ...

class NativeIndex:
    def __init__(
        self,
        analyzer: NativeAnalyzer,
        path: str | PathLike[str] | None,
        read_only: bool,
    ) -> None: ...
    def upsert_many(self, rows: list[tuple[str, str, str, list[str]]]) -> None: ...
    def delete(self, id: str) -> None: ...
    def reload(self) -> None: ...
    def search(
        self, request: NativeQuery, limit: int, offset: int
    ) -> list[tuple[str, float, str, str, list[str]]]: ...
    def search_ids(
        self, request: NativeQuery, limit: int, offset: int
    ) -> list[str]: ...
    def count(self, request: NativeQuery) -> int: ...
    def explain(
        self, request: NativeQuery, id: str
    ) -> tuple[float, list[tuple[str, str, str, str]]] | None: ...
    def suggest(self, prefix: str, limit: int, filters: list[str]) -> list[str]: ...
