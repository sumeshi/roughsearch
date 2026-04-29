import pytest

pytest.importorskip("duckdb")
pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")

from roughsearch.api.app import create_app


@pytest.mark.anyio
async def test_api_search(tmp_path):
    from roughsearch import Client

    with Client(str(tmp_path / "api.duckdb"), language="ja", create=True):
        pass
    app = create_app(str(tmp_path / "api.duckdb"), language="ja")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        add_response = await client.post(
            "/documents",
            json={
                "id": "doc-1",
                "title": "イーハトーヴォ",
                "body": "あのイーハトーヴォのすきとおった風、夏でも底に冷たさをもつ青いそら、うつくしい森で飾られたモリーオ市、郊外のぎらぎらひかる草の波。\n　またそのなかでいっしょになったたくさんのひとたち、ファゼーロとロザーロ、羊飼のミーロや、顔の赤いこどもたち、地主のテーモ、山猫博士のボーガント・デストゥパーゴなど、いまこの暗い巨きな石の建物のなかで考えていると、みんなむかし風のなつかしい青い幻燈のように思われます。",
                "language": "ja",
                "metadata": {"tags": ["literature"]},
            },
        )
        assert add_response.status_code == 201

        reindex_response = await client.post("/reindex")
        assert reindex_response.status_code == 200

        search_response = await client.post("/search", json={"query": "ボーガント", "language": "ja"})
        assert search_response.status_code == 200
        assert search_response.json()["total"] == 1
        assert search_response.json()["hits"][0]["body"] is None
