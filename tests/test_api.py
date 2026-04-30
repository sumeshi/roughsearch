import pytest

pytest.importorskip("duckdb")
pytest.importorskip("fastapi")

from roughsearch import Client
from roughsearch.api import routes
from roughsearch.search.query import SearchQuery


@pytest.mark.anyio
async def test_api_search_route(tmp_path):
    with Client(str(tmp_path / "api.duckdb"), language="ja", create=True) as service:
        await routes.add_document(
            payload=routes.DocumentIn(
                id="doc-1",
                title="イーハトーヴォ",
                body="あのイーハトーヴォのすきとおった風。山猫博士のボーガント・デストゥパーゴ。",
                language="ja",
                metadata={"tags": ["literature"]},
            ),
            service=service,
        )
        await routes.reindex(service=service)
        response = await routes.search(payload=SearchQuery(query="ボーガント", language="ja"), service=service)
    assert response.total == 1
    assert response.hits[0].body is None


@pytest.mark.anyio
async def test_api_document_crud_extensions(tmp_path):
    with Client(str(tmp_path / "api-extensions.duckdb"), language="en", create=True) as service:
        add_response = await routes.add_document(
            payload=routes.DocumentIn(id="doc-1", title="Guide", body="search api", language="en"),
            reindex=True,
            service=service,
        )
        assert add_response.count == 1

        search_response = await routes.search(
            payload=SearchQuery(query="search", language="en"),
            service=service,
        )
        assert search_response.total == 1

        update_response = await routes.update_document(
            doc_id="doc-1",
            payload=routes.DocumentUpdateIn(title="Guide v2", body="updated content", language="en"),
            reindex=True,
            service=service,
        )
        assert update_response.count == 1

        updated_document = await routes.get_document(doc_id="doc-1", service=service)
        assert updated_document.title == "Guide v2"

        updated_search = await routes.search(
            payload=SearchQuery(query="updated", language="en"),
            service=service,
        )
        assert updated_search.total == 1

        list_response = await routes.list_documents(limit=10, service=service)
        assert list_response[0].id == "doc-1"
        assert list_response[0].body_preview == ""

        delete_response = await routes.delete_document(doc_id="doc-1", service=service)
        assert delete_response.status_code == 204

        purge_response = await routes.purge(service=service)
        assert purge_response.count == 1

        with pytest.raises(routes.HTTPException) as excinfo:
            await routes.get_document(doc_id="doc-1", service=service)
        assert excinfo.value.status_code == 404


@pytest.mark.anyio
async def test_api_bulk_reindex_and_update_missing_document(tmp_path):
    with Client(str(tmp_path / "api-bulk.duckdb"), language="en", create=True) as service:
        bulk_response = await routes.add_documents_bulk(
            payload=routes.BulkDocumentsIn(
                documents=[
                    routes.DocumentIn(id="doc-1", title="One", body="bulk search", language="en"),
                    routes.DocumentIn(id="doc-2", title="Two", body="bulk search", language="en"),
                ]
            ),
            reindex=True,
            service=service,
        )
        assert bulk_response.count == 2

        search_response = await routes.search(
            payload=SearchQuery(query="bulk", language="en"),
            service=service,
        )
        assert search_response.total == 2

        with pytest.raises(routes.HTTPException) as excinfo:
            await routes.update_document(
                doc_id="missing",
                payload=routes.DocumentUpdateIn(title="Missing", body="nope", language="en"),
                service=service,
            )
        assert excinfo.value.status_code == 404
