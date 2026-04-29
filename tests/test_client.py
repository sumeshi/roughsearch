import pytest

pytest.importorskip("duckdb")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from roughsearch.api.app import create_app
from roughsearch import Client, HttpClient


def test_client_methods(tmp_path):
    with Client(str(tmp_path / "client.duckdb"), language="en", create=True):
        pass
    app = create_app(str(tmp_path / "client.duckdb"), language="en")
    from fastapi.testclient import TestClient

    test_client = TestClient(app)

    class TestableClient(HttpClient):
        def __init__(self) -> None:
            self.base_url = "http://testserver"
            self._client = test_client

    client = TestableClient()
    client.add("doc-1", title="Guide", body="search api")
    test_client.post("/reindex")
    result = client.search("search")
    assert result.total == 1
    assert result.hits[0].body is None
    assert client.delete("doc-1") is True
    test_client.post("/reindex")
    assert client.search("search").total == 0
