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
        response = self._client.post("/documents", json=payload)
        response.raise_for_status()
        return response.json()

    def add_document(self, **payload: Any) -> dict[str, Any]:
        response = self._client.post("/documents", json=payload)
        response.raise_for_status()
        return response.json()

    def add_documents(self, documents: list[dict[str, Any]]) -> dict[str, Any]:
        response = self._client.post("/documents/bulk", json={"documents": documents})
        response.raise_for_status()
        return response.json()

    def get_document(self, doc_id: str) -> dict[str, Any]:
        response = self._client.get(f"/documents/{doc_id}")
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

    def stats(self) -> dict[str, Any]:
        response = self._client.get("/stats")
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()


RoughSearchClient = HttpClient
