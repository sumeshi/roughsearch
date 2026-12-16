import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

import pytest

import roughsearch as rs

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "value,query",
    [
        ("getUserById", "get id"),
        ("HTTPConnectionError", "http error"),
        ("search_documents", "search documents"),
        ("src/roughsearch/index.py", "index.py"),
        ("0x80070005", "80070005"),
        ("2026-12-12T10:30:00Z", "2026-12-12"),
    ],
)
def test_identifiers(value, query):
    body = "🔎 " + value
    assert rs.match(query, body)
    with rs.Index() as index:
        index.add(1, body)
        (hit,) = index.search(query)
        assert hit.content == body and hit.matches
        for match in hit.matches:
            assert body[match.start : match.end] == match.text
        assert index.search_ids(value) == [1]


def test_source_update_and_context(tmp_path):
    path = tmp_path / "novel.txt"
    original = "春の風。\nイーハトーヴォの丘。\n青い森。"
    path.write_text(original, encoding="utf-8")
    with rs.Index(tmp_path / "db") as index:
        assert index.add_file(path, split="line") == 3
        index.add(7, "丘")
    path.unlink()
    with rs.Index(tmp_path / "db") as index:
        (hit,) = index.search("いーは")
        assert hit.path == str(path) and hit.line_start == hit.line_end == 2
        assert original[hit.start : hit.end] == hit.content
        assert "".join(index.context(hit)) == original
        assert index.context(hit, before=0, after=0) == [hit.content]
        with pytest.raises(ValueError):
            index.add_text(str(path), "変更", metadata={"name": "x" * 100_000})
        assert index.context(hit)[1] == hit.content
        index.add_text(str(path), "冬の風")
        assert not index.search("いーは")
        with pytest.raises(ValueError, match="no longer"):
            index.context(hit)
        index.add_text(str(path), "")
        assert index.stats().documents == 1


def test_chunk_offsets_and_budget():
    doc = "# 第一章\n山の上。\n\n# 第二章\n雨のあとに明るい青空が広がった。"
    sections = rs.chunks(doc, split="markdown")
    assert [(c.heading, c.line_start, c.line_end) for c in sections] == [
        ("第一章", 1, 3),
        ("第二章", 4, 5),
    ]
    assert [c.content for c in rs.chunks("雨。晴れ！", split="sentence")] == [
        "雨。",
        "晴れ！",
    ]
    chunks = rs.chunks("abcdefghijkl", max_chars=7, overlap=2)
    assert [c.content for c in chunks] == ["abcdefg", "fghijkl"]
    with pytest.raises(ValueError):
        rs.chunks(doc, max_chars=5, overlap=5)
    with rs.Index() as index:
        index.add_text("book", doc, split="markdown")
        (hit,) = index.search("青空", max_chars=5)
        assert hit.line_start == hit.line_end == 5
        assert hit.title == "第二章"
        assert (
            len(hit.content) <= 5 and "青空" in hit.content == doc[hit.start : hit.end]
        )
        assert not index.search("山", max_chars=0)
        assert index.context(hit)[-1] == sections[-1].content


def test_auto_relaxation_and_negatives():
    with rs.Index() as index:
        index.add(1, "privacy settings", metadata={"scope": "A"})
        index.add(2, "notification settings", metadata={"scope": "B"})
        index.add(3, "東京の会議")
        index.add(4, "map")
        assert index.search_ids("notificaton settings", mode="auto") == [2]
        assert (
            index.search_ids(
                "notificaton settings", mode="auto", filters={"scope": "A"}
            )
            == []
        )
        assert index.search_ids("settings -privacy", mode="auto") == [2]
        assert not index.search("名古屋 会議", mode="auto")
        assert not index.search("car", mode="auto")
        assert not index.search("", mode="auto")
        ids = index.search_ids("settings", mode="auto")
        assert len(ids) == len(set(ids)) == 2
        assert index.search_ids("settings", mode="auto", offset=1) == ids[1:]


def test_diversity_and_decay():
    now = datetime(2025, 1, 10, tzinfo=UTC)
    with rs.Index() as index:
        index.add("old", "駅の案内", metadata={"date": "2024-01-01", "priority": 1})
        index.add("new", "駅の案内", metadata={"date": "2025-01-10", "priority": 0})
        recent = rs.Recency("date", timedelta(days=7), now=now)
        assert index.search("駅", recency=recent)[0].id == "new"
        assert index.search("駅", importance="priority")[0].id == "old"
        assert len(index.search("駅", diversify=True)) == 1
        index.add_text("a", "駅の案内図。\n駅の出口。", split="line")
        index.add_text("b", "駅の時刻表。")
        hits = index.search("駅", diversify=True, limit=3)
        assert {h.path for h in hits} == {None, "a", "b"}
        assert sum(len(h.content) for h in index.search("駅", max_chars=7)) <= 7
        index.add(1, "水辺の散歩道" * 15 + "1")
        index.add(2, "水辺の散歩道" * 15 + "2")
        assert len(index.search("水辺", diversify=True)) == 1


def test_rrf():
    assert rs.fuse(["a", "b"], ["c", "b"]) == ["b", "a", "c"]
    assert rs.fuse(["a", "a", "b"], ["b", "a"], weights=[0, 1]) == ["b", "a"]
    with pytest.raises(ValueError):
        rs.fuse([], weights=[])


def test_source_definition_citations():
    benchmark = run_path(str(ROOT / "benchmarks/retrieval.py"))
    ranks = benchmark["check_sources"]()
    assert len(ranks) == 10
    assert all(1 <= rank <= 5 for rank in ranks)


def test_corpus():
    benchmark = run_path(str(ROOT / "benchmarks/retrieval.py"))
    rows, queries = benchmark["corpus"]()
    with rs.Index() as index:
        index.upsert_many(rows)
        scores = []
        for query, expected in queries:
            ids = index.search_ids(query, 10, mode="auto")
            scores.append(benchmark["metrics"](ids, expected))
            if query == "青いそら":
                assert index.search(query, limit=1, mode="auto")[0].id in expected
        assert sum(r for r, _, _ in scores) / len(scores) > 0.96
        assert sum(rr for _, rr, _ in scores) / len(scores) > 0.95


def test_official_download(monkeypatch):
    script = run_path(str(ROOT / "demo/aozora.py"))
    download = script["download"]
    zipdata = io.BytesIO()
    with ZipFile(zipdata, "w") as z:
        z.writestr(
            "sample.txt",
            "ポラーノの広場\r\n宮沢賢治\r\n\r\n｜空《そら》［＃注］\r\n底本：テスト".encode(
                "cp932"
            ),
        )
    urls = []

    def fetch(url):
        urls.append(url)
        return (
            b'<a href="files/1935_ruby_1.zip">'
            if url.endswith(".html")
            else zipdata.getvalue()
        )

    monkeypatch.setitem(download.__globals__, "fetch", fetch)
    assert download("ポラーノの広場") == "空"
    assert urls == [
        "https://www.aozora.gr.jp/cards/000081/card1935.html",
        "https://www.aozora.gr.jp/cards/000081/files/1935_ruby_1.zip",
    ]
    monkeypatch.setitem(
        script["BOOKS"]["ポラーノの広場"], "url", "https://example.org/card1935.html"
    )
    with pytest.raises(ValueError):
        download("ポラーノの広場")


def test_markdown_citations_and_path(tmp_path):
    doc = "# Guide\n```python\n# A comment\nvalue = 1\n```\n## Notes\nWind"
    path = tmp_path / "PolanoGuide.md"
    path.write_text(doc, encoding="utf-8")
    assert [c.heading for c in rs.chunks(doc, split="markdown")] == ["Guide", "Notes"]
    with rs.Index() as index:
        assert index.add_file(path) == 2
        hits = index.search("PolanoGuide.md Wind")
        assert len(hits) == 1
        hit = hits[0]
        assert hit.title == "Notes" and hit.line_start == 6
        assert hit.content == doc[hit.start : hit.end]
        assert index.search("comment")[0].title == "Guide"
        with pytest.raises(ValueError):
            index.add(1, "text", metadata={"_rs_path": str(path)})


def test_stats_preserve_reader_snapshot_after_replacements(tmp_path):
    with rs.Index(tmp_path) as writer:
        writer.add(0, "first")
        with rs.Index(tmp_path, read_only=True) as reader:
            for n in range(12):
                writer.add(n, "updated")
            assert reader.stats().documents == 1
            assert reader.search_ids("first") == [0]
            reader.reload()
            assert reader.stats().documents == 12
            assert reader.stats().size_bytes > 0


def test_auto_expands_only_unambiguous_readings():
    with rs.Index() as index:
        index.upsert_many(
            list(
                enumerate(["川", "小川", "橋", "箸", "吊橋", "割り箸", "酒", "日本酒"])
            )
        )
        assert index.search_ids("かわ", mode="auto") == [0, 1]
        assert index.search_ids("さけ", mode="auto") == [6, 7]
        assert set(index.search_ids("はし", mode="auto")) == {2, 3}
        assert index.search_ids("かわ -小川", mode="auto") == [0]
        assert index.search_ids("かわ", mode="auto", limit=1) == [0]
        assert index.search_ids("かわ", mode="auto", offset=1) == [1]
        assert index.search_ids("かわ") == [0]


def test_reading_expansion_keeps_source_filter():
    with rs.Index() as index:
        index.add(1, "猫", metadata={"book": "A"})
        index.add(2, "山猫", metadata={"book": "B"})
        assert index.search_ids("ねこ", mode="auto") == [1, 2]
        assert index.search_ids("ねこ", mode="auto", filters={"book": "A"}) == [1]
        assert index.search_ids("ねこ", mode="auto", filters={"book": "B"}) == []


def test_budget_preserves_multiple_terms_and_answer():
    text = "議事録は保管済み。\n" * 120 + "次回の読書会は水曜日です。"
    with rs.Index() as index:
        index.add_text("meeting", text, max_chars=2000)
        (hit,) = index.search("議事録 読書会", max_chars=60, mode="auto")
        assert "議事録" in hit.content and "読書会は水曜日" in hit.content
        assert len(hit.content) == 60
        assert text[hit.start : hit.end] == hit.content
        assert hit.line_end == 121
        (tiny,) = index.search("読書会", max_chars=1)
        assert tiny.content in "読書会" and len(tiny.content) == 1


def test_replay_chronology_and_missing_evidence():
    import json

    replay = run_path(str(ROOT / "benchmarks/retrieval.py"))["replay"]
    events = [
        {"op": "query", "query": "読書会", "relevant": []},
        {"op": "upsert", "id": 1, "body": "読書会は月曜日"},
        {"op": "query", "query": "読書会", "relevant": [1], "evidence": "月曜日"},
        {"op": "upsert", "id": 1, "body": "読書会は水曜日"},
        {"op": "query", "query": "読書会", "relevant": [1], "evidence": "月曜日"},
        {"op": "query", "query": "読書会", "relevant": []},
        {"op": "delete", "id": 1},
        {"op": "query", "query": "読書会", "relevant": []},
        {"op": "query", "query": "読書会"},
    ]
    report = replay(map(json.dumps, events))
    assert report["queries"] == 6 and report["recall"] == 1.0
    assert report["missing_evidence_lines"] == [5]
    assert report["false_positive_lines"] == [6]
    assert "読書会" not in str(report)
    with pytest.raises(ValueError, match="line 1"):
        replay([json.dumps(events[2])])
