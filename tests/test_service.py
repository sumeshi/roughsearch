import pytest

import roughsearch as rs


def test_service_page(tmp_path):
    with rs.Index(tmp_path) as index:
        index.upsert_many(
            [
                (
                    1,
                    "ワイヤレスイヤホン",
                    "軽量",
                    {
                        "brand": "A",
                        "price": 7900,
                        "category": "通勤",
                        "date": "2026-01-01",
                        "article": "a",
                    },
                ),
                (
                    2,
                    "",
                    "ワイヤレスイヤホン",
                    {
                        "brand": "A",
                        "price": 10000,
                        "category": "通勤",
                        "date": "2026-01-02",
                        "article": "a",
                    },
                ),
                (
                    3,
                    "",
                    "ワイヤレスイヤホン",
                    {
                        "brand": "B",
                        "price": 8200,
                        "category": "運動",
                        "date": "2026-01-03",
                        "article": "b",
                    },
                ),
                (
                    4,
                    "",
                    "ワイヤレスイヤホン",
                    {
                        "brand": "C",
                        "price": 10001,
                        "category": "運動",
                        "date": "2026-02-01",
                        "article": "c",
                    },
                ),
                (5, "", "別製品", {"brand": "D", "price": 8000}),
            ]
        )
        q = "ワイヤレスイヤホン"
        filters = {
            "price": {"lte": 10000},
            "date": {"gte": "2026-01-01", "lt": "2026-02-01"},
        }
        options = {
            "filters": filters,
            "facets": ["brand", "category", "missing"],
            "group_by": "article",
            "limit": 1,
        }
        page = index.search_page(q, **options)
        assert page.total == index.count(q, filters=filters) == 3
        assert page.group_count == 2
        assert page.facets == {
            "brand": {"A": 2, "B": 1},
            "category": {"運動": 1, "通勤": 2},
            "missing": {},
        }
        assert [h.id for h in page.hits] == [1]
        assert page.next_cursor
        end = index.search_page(q, cursor=page.next_cursor, **options)
        assert [h.id for h in end.hits] == [3]
        assert end.next_cursor is None and end.facets == page.facets
        assert index.search_page(q, filters=filters).hits == index.search(
            q, filters=filters
        )
        assert index.search_ids(q, filters={**filters, "brand": "B"}) == [3]
        assert not index.explain(q, 4, filters=filters)
        assert index.explain(q, 1, filters=filters).score == pytest.approx(
            page.hits[0].score
        )
        assert not index.suggest("ワイヤ", filters={"price": {"gt": 10001}})
        assert index.suggest("ワイヤ", filters=filters)
        assert 4 not in [h.id for h in index.similar(1, filters=filters)]
        with pytest.raises(ValueError, match="cursor"):
            index.search_page("イヤホン", cursor=page.next_cursor, **options)
        index.delete(1)
        with pytest.raises(ValueError, match="cursor"):
            index.search_page(q, cursor=page.next_cursor, **options)
        assert index.search_page(q, **options).total == 2
    with rs.Index(tmp_path, read_only=True) as reader:
        assert reader.search_page(q, **options).facets["brand"] == {"A": 1, "B": 1}


def test_cursor_ties_across_segments_and_missing_groups():
    with rs.Index() as index:
        index.upsert_many(((i, "Python") for i in range(40)), batch_size=10)
        cursor = None
        ids = []
        while True:
            page = index.search_page(
                "Python", limit=3, cursor=cursor, group_by="article", facets=["brand"]
            )
            assert page.group_count == page.total == 40 and page.facets == {"brand": {}}
            ids.extend(h.id for h in page.hits)
            cursor = page.next_cursor
            if not cursor:
                break
        assert ids == index.search_ids("Python", limit=40)
        assert len(set(ids)) == 40
        assert index.search_page("unknown", facets=["k"]).facets == {"k": {}}
        for invalid in ("", "invalid", "あ" * 16):
            with pytest.raises(ValueError, match="cursor"):
                index.search_page("Python", cursor=invalid)
        with pytest.raises(ValueError, match="limit"):
            index.search_page("Python", limit=0)
        with pytest.raises(TypeError):
            index.search_page("Python", facets="brand")


def test_numeric_ranges_preserve_types_precision_and_boundaries():
    numbers = [
        -1e40,
        -20,
        -10.1,
        -10,
        -1.02,
        -1.01,
        -1,
        -0.01,
        -1e-20,
        0,
        1e-20,
        1,
        1.01,
        1.02,
        10,
        10.1,
        20,
        2**53,
        2**53 + 1,
        1e40,
    ]
    with rs.Index() as index:
        index.upsert_many(
            (i, "", "data", {"amount": x})
            for i, x in enumerate(numbers + [None, False, "1", "2026-01-02"])
        )
        for j, x in enumerate(numbers):
            for op, expected in (
                ("lt", range(j)),
                ("lte", range(j + 1)),
                ("gt", range(j + 1, len(numbers))),
                ("gte", range(j, len(numbers))),
            ):
                assert set(
                    index.search_ids("data", filters={"amount": {op: x}})
                ) == set(expected)
        assert index.count("data", filters={"amount": {"gte": 1.0, "lte": 1}}) == 1
        assert index.count("data", filters={"amount": {"lte": "2026-01-02"}}) == 1
        for invalid in (
            {},
            {"min": 1},
            {"gt": True},
            {"gte": "2026-02-30"},
            {"lte": float("nan")},
            {"gt": 1, "gte": 2},
            {"lte": 2, "gt": "2026-01-01"},
            {"gt": 1, "lt": 0},
        ):
            with pytest.raises(ValueError):
                index.count("data", filters={"amount": invalid})


def test_sync_and_stats(tmp_path):
    docs = [
        (1, "", "Python API", {"published": True, "date": "2026-01-02"}, ["code"]),
        ("1", "Rust"),
        (3, "Python"),
    ]
    with rs.Index(tmp_path) as index:
        assert index.stats().documents == 0
        assert index.sync(iter(docs)) == rs.SyncResult(3, 0, 0, 0)
        before = index.stats()
        assert before.documents == 3 and before.vocabulary == 4
        assert before.size_bytes > 0 and before.segments > 0
        token = index.search_page("python", limit=1).next_cursor
        assert index.sync(
            [(1, "", "Python API", {"date": "2026-01-02", "published": True}, ["code"])]
        ) == rs.SyncResult(0, 0, 1, 0)
        assert index.stats() == before
        assert index.search_page("python", cursor=token).hits
        assert index.sync(
            [(1, "API"), (2, "Java")], deleted_ids=["1", 999]
        ) == rs.SyncResult(1, 1, 0, 1)
        assert index.stats().vocabulary == 3
        assert index.search_ids("Python") == [3]
        assert index.sync([(1, "API")], prune=True) == rs.SyncResult(0, 0, 1, 2)
        assert index.stats().documents == index.stats().vocabulary == 1
        for rows, deleted in [
            ([(2, "extra"), (2, "duplicate")], []),
            ([(1, "change")], [1]),
        ]:
            with pytest.raises(ValueError, match="duplicate"):
                index.sync(rows, deleted_ids=deleted)
            assert index.search_ids("API") == [1] and index.stats().documents == 1
        assert index.sync([]).deleted == 0
    with rs.Index(tmp_path, read_only=True) as index:
        assert index.stats().documents == 1
        with pytest.raises(ValueError, match="read-only"):
            index.sync([])
    with rs.Index(tmp_path) as index:
        assert index.sync([], prune=True).deleted == 1
        assert index.stats().vocabulary == 0


def test_field_weights_and_tags(tmp_path):
    with rs.Index(tmp_path) as index:
        index.add(1, "", title="Python")
        index.add(2, "Python")
        index.add(3, "", tags=["Python", "言語"])
        assert index.search_ids("Python") == [1, 3, 2]
        assert index.search("Python")[1].tags == ("Python", "言語")
        with pytest.raises(ValueError, match="tags"):
            index.add(4, "", tags="python")
    with rs.Index(tmp_path, read_only=True, weights={"tags": 3, "title": 0.5}) as index:
        assert index.search_ids("Python") == [3, 2, 1]
        assert index.explain("Python", 3).matches[0].field == "tags"
    for weights in ({"name": 1}, {"tags": 0}, {"body": float("inf")}):
        with pytest.raises(ValueError, match="weights"):
            rs.Index(weights=weights)


def test_filtered_browsing(tmp_path):
    with rs.Index(tmp_path) as index:
        index.upsert_many(
            [
                (
                    1,
                    "",
                    "worker timeout",
                    {"host": "a", "at": "2026-01-02T09:00:00+09:00"},
                ),
                (
                    2,
                    "",
                    "worker ready",
                    {"host": "b", "at": "2026-01-01T19:00:00.000000001-05:00"},
                ),
                (
                    3,
                    "",
                    "worker timeout",
                    {"host": "b", "at": "2026-01-02T00:00:00.000000002Z"},
                ),
                (4, "", "worker timeout", {"host": "c", "at": "2026-01-02T00:00:00Z"}),
            ]
        )
    with rs.Index(tmp_path) as index:
        start = "2026-01-02T00:00:00Z"
        window = {"gte": start, "lt": "2026-01-02T00:00:00.000000002Z"}
        filters = {"host": {"in": ["b", "a", "b"]}, "at": window}
        assert index.search_ids("timeout", filters=filters) == [1]
        assert index.count(None, filters=filters) == 2
        assert index.count("", filters=filters) == 0
        assert set(index.search_ids(None, filters=filters, mode="auto")) == {1, 2}
        assert index.search(None, filters=filters, mode="auto") == index.search(
            None, filters=filters
        )
        assert index.search_ids(None, filters={"at": start}) == [4]
        assert index.search_ids(
            None, filters={"at": {"gt": start, "lte": "2026-01-02T00:00:00.000000001Z"}}
        ) == [2]
        first = index.search_page(
            None, filters=filters, limit=1, facets=["host", "hos", "zzz"]
        )
        assert first.total == 2 and first.next_cursor
        assert first.facets == {"host": {"a": 1, "b": 1}, "hos": {}, "zzz": {}}
        hit = first.hits[0]
        assert hit.score == 0 and not hit.matches and not hit.snippet
        filters["host"] = {"in": ["a", "b"]}
        second = index.search_page(None, filters=filters, cursor=first.next_cursor)
        assert {hit.id, second.hits[0].id} == {1, 2}
        assert second.next_cursor is None
        with pytest.raises(ValueError):
            index.search_page(None, filters={"host": "c"}, cursor=first.next_cursor)
        index.add(1, "updated", metadata={"host": "b", "at": start})
        assert index.search_ids(None, filters={"at": start, "host": "b"}) == [1]
        assert index.count("timeout", filters=filters) == 0


def test_membership_preserves_scalar_types_and_scores():
    with rs.Index() as index:
        index.upsert_many(
            (i, "", "worker", {"key": value})
            for i, value in enumerate([True, 1, "1", None])
        )
        index.add(4, "worker")
        filters = {"key": {"in": (True, "1", None)}}
        hits = index.search("worker")
        assert index.search("worker", filters=filters) == [
            h for h in hits if h.id in {0, 2, 3}
        ]
        assert index.suggest("wor", filters=filters) == ["worker"]
        empty = {"key": {"in": []}}
        assert not index.count(None, filters=empty)
        assert not index.suggest("wor", filters=empty)
        assert not index.search("worker", filters=empty)
        for invalid in (
            None,
            {},
            {"key": {"in": "abc"}},
            {"key": {"in": [1], "gt": 0}},
        ):
            with pytest.raises(ValueError):
                index.count(None, filters=invalid)
        with pytest.raises(TypeError):
            index.count(None, filters={"key": {"in": [[1]]}})


def test_time_range_requires_explicit_zone_and_valid_precision():
    with rs.Index() as index:
        for value in (
            "2026-01-01T00:00:00",
            "2026-01-01T00:00:00+00:60",
            "2026-01-01T00:00:00.0000000001Z",
            "2026-02-30T00:00:00Z",
            "2026-01-01",
        ):
            with pytest.raises(ValueError):
                index.count(
                    None, filters={"at": {"gt": value, "lt": "2026-03-01T00:00:00Z"}}
                )


def test_group_and_facet_across_batches():
    with rs.Index() as index:
        index.upsert_many(
            (i, "", "worker", {"host": host, "event": i})
            for i, host in enumerate(["a", "b", "a"])
        )
        index.add(3, "worker", metadata={"host": "b", "event": 3})
        index.add(4, "worker", metadata={"event": 4})
        page = index.search_page(
            None, filters={"event": {"gte": 0}}, facets=["host"], group_by="host"
        )
        assert page.total == 5 and page.group_count == 3
        assert page.facets == {"host": {"a": 2, "b": 2}}
        assert {hit.metadata.get("host") for hit in page.hits} == {"a", "b", None}
