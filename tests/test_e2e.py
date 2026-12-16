import pytest

pytest.importorskip("duckdb")
pytest.importorskip("fastapi")
httpx = pytest.importorskip("httpx")

from anyio.to_thread import current_default_thread_limiter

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
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as raw,
    ):
        assert app.version == roughsearch.__version__
        stats = await raw.get("/stats")
        assert stats.json() == {"total_documents": 1, "languages": {"ja": 1}}
        response = await raw.post("/search", json={"query": "ボーガント"})
        assert response.status_code == 200
        assert response.json()["total"] == 1


@pytest.mark.anyio
async def test_lifespan_with_unlimited_workers_closes_on_error(tmp_path, monkeypatch):
    db_path = tmp_path / "lifespan.duckdb"
    with roughsearch.Client(str(db_path), language="ja", create=True):
        pass
    app = create_app(str(db_path))
    service = app.state.roughsearch
    closed = []
    close = service.close

    def record_close():
        close()
        closed.append(True)

    monkeypatch.setattr(service, "close", record_close)
    limiter = current_default_thread_limiter()
    previous = limiter.total_tokens
    try:
        limiter.total_tokens = float("inf")
        with pytest.raises(RuntimeError, match="interrupted"):
            async with app.router.lifespan_context(app):
                raise RuntimeError("interrupted")
    finally:
        limiter.total_tokens = previous
    assert closed == [True]
