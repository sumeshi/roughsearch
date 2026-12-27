import pytest

from roughsearch import Index


def test_time_sort_is_global_and_preserves_scores(tmp_path):
    key = "event.time, 日時"
    with Index(tmp_path) as index:
        times = [
            "2026-01-01T09:00:00.000000001+09:00",
            "2025-12-31T23:59:59.999999999Z",
            "2026-01-01",
            "2025-12-31T19:00:00.000000002-05:00",
            None,
            "invalid",
        ]
        index.upsert_many(
            ((i, "", "worker", {key: t, "host": i % 2}) for i, t in enumerate(times)),
            batch_size=2,
        )
        index.add(6, "worker", metadata={"host": 0})
    with Index(tmp_path, read_only=True) as index:
        original = index.search("worker")
        for descending, order in [(True, [3, 0, 2, 1]), (False, [1, 2, 0, 3])]:
            options = {"sort_by": key, "descending": descending}
            ids = index.search_ids("worker", **options)
            assert ids[:4] == order and set(ids[4:]) == {4, 5, 6}
            assert index.search_ids("worker", 2, offset=1, **options) == order[1:3]
            hits = index.search("worker", **options)
            assert [h.id for h in hits] == ids
            assert {h.id: h for h in hits} == {h.id: h for h in original}
            assert index.search_ids(None, filters={"host": 1}, **options)[:2] == [
                n for n in order if n % 2
            ]
            page = index.search_page(
                "worker", 2, facets=["host"], group_by="host", **options
            )
            assert page.total == 7 and page.facets == {"host": {0: 4, 1: 3}}
            assert [h.id for h in page.hits] == order[:2]


def test_time_cursor_with_ties_and_missing_values():
    with Index() as index:
        index.upsert_many(
            (i, "", "worker", {"at": "2026-01-02"} if i % 2 else {}) for i in range(13)
        )
        expected = index.search_ids("worker", sort_by="at")
        page = index.search_page("worker", 2, sort_by="at")
        with pytest.raises(ValueError, match="cursor"):
            index.search_page(
                "worker", cursor=page.next_cursor, sort_by="at", descending=False
            )
        with pytest.raises(ValueError, match="cursor"):
            index.search_page("worker", cursor=page.next_cursor, sort_by="created")
        ids = [h.id for h in page.hits]
        while page.next_cursor:
            page = index.search_page("worker", 2, sort_by="at", cursor=page.next_cursor)
            ids.extend(h.id for h in page.hits)
        assert ids == expected and len(set(ids)) == 13
        for invalid in (
            {"sort_by": ""},
            {"descending": False},
            {"sort_by": "at", "mode": "auto"},
        ):
            with pytest.raises(ValueError):
                index.search_ids("worker", **invalid)
        with pytest.raises(ValueError):
            index.search("worker", sort_by="at", diversify=True)


@pytest.mark.parametrize("ids_only", [False, True])
def test_scan_pins_one_snapshot_across_batches(tmp_path, ids_only):
    with Index(tmp_path) as index:
        index.upsert_many(
            ((i, "", "worker timeout", {"host": i % 3}) for i in range(101)),
            batch_size=30,
        )
        index.delete_many([0, 1, 2])
        filters = {"host": {"in": [0, 2]}}
        expected = {h.id: h for h in index.search("worker", 101, filters=filters)}
        scan = index.scan_ids if ids_only else index.scan
        stream = scan("worker", filters=filters, batch_size=3)
        first = next(stream)
        index.delete_many(range(101))
        index.add("new", "worker", metadata={"host": 0})
        items = [first, *stream]
        assert len(items) == len(expected)
        if ids_only:
            assert set(items) == set(expected)
        else:
            assert {h.id: h for h in items} == expected
        assert list(index.scan_ids(None, filters=filters)) == ["new"]
        assert not list(scan("absent"))
        for size in (0, None, True):
            with pytest.raises(ValueError, match="batch_size"):
                next(scan("worker", batch_size=size))


def test_batch_replacements_deletes_and_rollback(tmp_path):
    with Index(tmp_path) as index:
        index.upsert_many((n, "old") for n in range(1000))
        index.upsert_many(
            [(n, "new") for n in range(1000)] + [(0, "last")], batch_size=None
        )
        assert index.count("old") == 0
        assert index.count("new") == 999
        assert index.search_ids("last") == [0]
        index.delete_many((n for n in [0, 0, 1001, "1"]), batch_size=2)
        assert index.count("new") == 999 and not index.count("last")
        for size in (0, -1, True):
            with pytest.raises(ValueError):
                index.delete_many([], batch_size=size)
        with pytest.raises(TypeError):
            index.delete_many("abc")
        with pytest.raises(ValueError):
            index.delete_many([1, "x" * 70000], batch_size=None)
        with pytest.raises(ValueError):
            index.delete_many([1, 2, 3, ""], batch_size=2)
        assert index.count("new") == 997
        with pytest.raises(ValueError, match="too long"):
            index.upsert_many(
                [(i, "bad") for i in range(500)]
                + [(501, "", "bad", {"k": "x" * 70000})]
            )
        assert index.count("new") == 997 and index.count("bad") == 0
    with Index(tmp_path, read_only=True) as index:
        assert set(index.scan_ids("new")) == set(range(3, 1000))
        with pytest.raises(ValueError):
            index.delete_many([1])
