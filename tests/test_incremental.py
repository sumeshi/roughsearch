import asyncio
from contextlib import aclosing
from threading import Event

import pytest

from roughsearch import Index


@pytest.mark.asyncio
async def test_stream_skips_stale_results_and_bounds_pending_work(monkeypatch):
    with Index() as index:
        index.upsert_many(
            [(1, "", "認証", {"team": "A"}), (2, "", "認証", {"team": "B"})]
        )
        search = index.search
        calls = []
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        release = Event()

        def slow(query, *args, **kwargs):
            calls.append(query)
            if query == "に":
                loop.call_soon_threadsafe(started.set)
                assert release.wait(timeout=5)
            return search(query, *args, **kwargs)

        monkeypatch.setattr(index, "search", slow)

        async def inputs():
            yield "に"
            await started.wait()
            for text in ("にん", "にんし", "にんしょ", "にんしょ"):
                yield text
            release.set()

        async with asyncio.timeout(10):
            stream = index.search_stream(inputs(), filters={"team": "A"})
            results = [(q, [h.id for h in hits]) async for q, hits in stream]
        assert calls == ["に", "にんしょ"]
        assert results == [("にんしょ", [1])]


@pytest.mark.asyncio
async def test_stream_clear_and_close():
    closed = asyncio.Event()

    async def inputs():
        try:
            yield ""
            await asyncio.Event().wait()
        finally:
            closed.set()

    with Index() as index:
        async with aclosing(index.search_stream(inputs())) as stream:
            assert await anext(stream) == ("", [])
        assert closed.is_set()


@pytest.mark.asyncio
async def test_stream_propagates_input_error():
    async def inputs():
        yield "a"
        raise ValueError("input failed")

    with Index() as index, pytest.raises(ValueError, match="input failed"):
        await anext(index.search_stream(inputs()))


def test_auto_prefers_verbatim_spelling_and_preserves_pagination():
    with Index() as index:
        index.upsert_many([(1, "ユーザー"), (2, "ユーザ"), (3, "ﾕｰｻﾞ")])
        ids = index.search_ids("ﾕｰｻﾞ", mode="auto")
        assert ids[0] == 3 and set(ids) == {1, 2, 3}
        assert index.search("ﾕｰｻﾞ", mode="auto", limit=1)[0].id == 3
        assert index.search_ids("ﾕｰｻﾞ", mode="auto", offset=1) == ids[1:]
        assert index.search_ids("ﾕｰｻﾞ", mode="auto", limit=0) == []
        with pytest.raises(ValueError):
            index.search_ids("ﾕｰｻﾞ", mode="auto", offset=-1)


def test_auto_ids_agree_with_hits_across_fallbacks():
    with Index() as index:
        index.upsert_many(
            [
                ("a", "青いそら"),
                ("b", "森と空"),
                ("c", "青い空"),
                ("d", "認証"),
                ("e", "承認"),
                ("f", "notification settings"),
            ]
        )
        for query in (
            "青いそら",
            "青い空",
            "にんしょ",
            "承認 -認証",
            "notificaton settings",
            "森の空を探したい",
        ):
            hits = index.search(query, mode="auto")
            assert index.search_ids(query, mode="auto") == [h.id for h in hits]


@pytest.mark.asyncio
async def test_cancel_stream_stops_reading_inputs():
    started = asyncio.Event()
    closed = asyncio.Event()

    async def inputs():
        try:
            started.set()
            await asyncio.Event().wait()
            yield "never"
        finally:
            closed.set()

    with Index() as index:
        result = asyncio.create_task(anext(index.search_stream(inputs())))
        await started.wait()
        result.cancel()
        with pytest.raises(asyncio.CancelledError):
            await result
        assert closed.is_set()
