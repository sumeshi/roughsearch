from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Self

from roughsearch.search.query import SearchResponse


class BaseClient(ABC):
    @abstractmethod
    def add(
        self,
        id: str,
        title: str,
        body: str,
        *,
        reindex: bool = False,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
        source_uri: str | None = None,
        parent_id: str | None = None,
        chunk_id: str | None = None,
        chunk_index: int = 0,
        heading_path: str | None = None,
    ) -> None | dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def search(self, query: str, **kwargs: Any) -> SearchResponse:
        raise NotImplementedError

    @abstractmethod
    def delete(self, id: str) -> Any:
        raise NotImplementedError

    @abstractmethod
    def stats(self) -> dict[str, Any]:
        raise NotImplementedError

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
