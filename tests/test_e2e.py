import pytest

pytest.importorskip("duckdb")
pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")

import roughsearch
from roughsearch.api.app import create_app


@pytest.mark.anyio
async def test_embedded_and_http_client_share_interface(tmp_path):
    db_path = tmp_path / "e2e.duckdb"
    with roughsearch.Client(str(db_path), language="ja", create=True) as embedded:
        embedded.add(
            "doc-1",
            title="イーハトーヴォ",
            body="あのイーハトーヴォのすきとおった風、夏でも底に冷たさをもつ青いそら、うつくしい森で飾られたモリーオ市、郊外のぎらぎらひかる草の波。\n　またそのなかでいっしょになったたくさんのひとたち、ファゼーロとロザーロ、羊飼のミーロや、顔の赤いこどもたち、地主のテーモ、山猫博士のボーガント・デストゥパーゴなど、いまこの暗い巨きな石の建物のなかで考えていると、みんなむかし風のなつかしい青い幻燈のように思われます。",
        )
        embedded.reindex()

    app = create_app(str(db_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as raw:
        response = await raw.post("/search", json={"query": "ボーガント"})
        assert response.status_code == 200
        assert response.json()["total"] == 1
