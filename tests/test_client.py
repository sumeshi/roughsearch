import pytest

pytest.importorskip("httpx")

from roughsearch.client import HttpClient


class DummyResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self._payload


class DummyTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict | None, dict | None]] = []

    def post(self, path, json=None, params=None):
        self.calls.append(("POST", path, json, params))
        if path == "/search":
            return DummyResponse({"query": json["query"], "total": 1, "hits": []})
        return DummyResponse({"ok": True, "count": 1})

    def put(self, path, json=None, params=None):
        self.calls.append(("PUT", path, json, params))
        return DummyResponse({"ok": True, "count": 1})

    def get(self, path, params=None):
        self.calls.append(("GET", path, None, params))
        if path == "/stats":
            return DummyResponse({"total_documents": 1, "languages": {"en": 1}})
        if path.startswith("/documents/"):
            return DummyResponse({"id": "doc-1", "title": "Guide", "body": "search api"})
        return DummyResponse([{"id": "doc-1", "body_preview": "", "title": "Guide", "language": "en"}])

    def delete(self, path):
        self.calls.append(("DELETE", path, None, None))
        return DummyResponse({}, status_code=204)

    def close(self) -> None:
        return None


def test_client_methods():
    transport = DummyTransport()

    class TestableClient(HttpClient):
        def __init__(self) -> None:
            self.base_url = "http://testserver"
            self._client = transport

    client = TestableClient()

    client.add("doc-1", title="Guide", body="search api", reindex=True)
    client.add_document(id="doc-2", title="Guide 2", body="body", reindex=False)
    client.add_documents([{"id": "doc-3", "title": "Bulk", "body": "bulk"}], reindex=True)
    client.update_document("doc-1", id="ignored", title="Guide v2", body="updated api", reindex=True)
    client.get_document("doc-1")
    client.list_documents(limit=10)
    result = client.search("search")
    deleted = client.delete("doc-1")
    purge = client.purge()
    stats = client.stats()

    assert result.total == 1
    assert deleted is True
    assert purge["count"] == 1
    assert stats["total_documents"] == 1
    assert ("POST", "/documents", {"id": "doc-1", "title": "Guide", "body": "search api"}, {"reindex": "true"}) in transport.calls
    assert ("POST", "/documents/bulk", {"documents": [{"id": "doc-3", "title": "Bulk", "body": "bulk"}]}, {"reindex": "true"}) in transport.calls
    assert ("PUT", "/documents/doc-1", {"title": "Guide v2", "body": "updated api"}, {"reindex": "true"}) in transport.calls
    assert ("GET", "/documents", None, {"limit": 10}) in transport.calls
