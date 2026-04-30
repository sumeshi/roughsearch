from __future__ import annotations

from typing import Any

import httpx

from roughsearch.base import BaseClient
from roughsearch.search.query import SearchResponse


class HttpClient(BaseClient):
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=30.0)

    def add(self, id: str, title: str, body: str, **kwargs: Any) -> dict[str, Any]:
        payload = {"id": id, "title": title, "body": body, **kwargs}
        reindex = bool(payload.pop("reindex", False))
        response = self._client.post("/documents", json=payload, params={"reindex": str(reindex).lower()})
        response.raise_for_status()
        return response.json()

    def add_document(self, **payload: Any) -> dict[str, Any]:
        reindex = bool(payload.pop("reindex", False))
        response = self._client.post("/documents", json=payload, params={"reindex": str(reindex).lower()})
        response.raise_for_status()
        return response.json()

    def add_documents(self, documents: list[dict[str, Any]], reindex: bool = False) -> dict[str, Any]:
        response = self._client.post(
            "/documents/bulk",
            json={"documents": documents},
            params={"reindex": str(reindex).lower()},
        )
        response.raise_for_status()
        return response.json()

    def update_document(self, doc_id: str, **payload: Any) -> dict[str, Any]:
        reindex = bool(payload.pop("reindex", False))
        payload.pop("id", None)
        response = self._client.put(
            f"/documents/{doc_id}",
            json=payload,
            params={"reindex": str(reindex).lower()},
        )
        response.raise_for_status()
        return response.json()

    def get_document(self, doc_id: str) -> dict[str, Any]:
        response = self._client.get(f"/documents/{doc_id}")
        response.raise_for_status()
        return response.json()

    def list_documents(self, language: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if language is not None:
            params["language"] = language
        response = self._client.get("/documents", params=params)
        response.raise_for_status()
        return response.json()

    def search(self, query: str, **kwargs: Any) -> SearchResponse:
        payload = {"query": query, **kwargs}
        response = self._client.post("/search", json=payload)
        response.raise_for_status()
        return SearchResponse.model_validate(response.json())

    def delete(self, id: str) -> bool:
        response = self._client.delete(f"/documents/{id}")
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True

    def purge(self) -> dict[str, Any]:
        response = self._client.post("/purge")
        response.raise_for_status()
        return response.json()

    def stats(self) -> dict[str, Any]:
        response = self._client.get("/stats")
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()


RoughSearchClient = HttpClient
