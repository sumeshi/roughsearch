import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from roughsearch import Hit, Index


def test_search_mixed_japanese_and_english():
    with Index() as index:
        index.upsert_many(
            [
                ("a", "OAuth2の認証トークンを更新したい。"),
                ("b", "OAuth2の仕様"),
                ("c", "認証の手順"),
            ]
        )
        for word in ("認証", "にんしょう", "ニンショウ", "ninshou"):
            query = f"{word} ｏＡｕｔｈ２"
            assert index.search_ids(query) == ["a"]
            (hit,) = index.search(query)
            assert isinstance(hit, Hit)
            assert hit.id == "a" and hit.score > 0
            assert "<mark>認証</mark>" in hit.snippet
            assert "<mark>OAuth2</mark>" in hit.snippet


def test_technical_names_are_literal_and_preserve_original_spelling():
    with Index() as index:
        names = ["C++", "C#", ".NET", "Node.js", "HTTP/2", "refresh_token"]
        index.upsert_many((i, f"{name}の解説") for i, name in enumerate(names))
        for i, name in enumerate(names):
            assert index.search_ids(name.lower()) == [i]
            assert index.search(name.lower())[0].snippet == f"<mark>{name}</mark>の解説"
        assert index.search_ids("Ｃ＋＋") == [0]
        assert not index.search("C")


def test_snippet_uses_original_offsets_and_escapes_html():
    with Index() as index:
        index.add("d", "<b>ｺｰﾋｰ</b> & 走った")
        (hit,) = index.search("こーひー 走る")
        assert (
            hit.snippet
            == "&lt;b&gt;<mark>ｺｰﾋｰ</mark>&lt;/b&gt; &amp; <mark>走っ</mark>た"
        )


def test_long_japanese_document():
    with Index() as index:
        index.add("a", "今日は晴天です。" * 3000 + "最後の認証")
        (hit,) = index.search("ninshou")
        assert "<mark>認証</mark>" in hit.snippet
        assert len(hit.snippet) < 200


def test_upserts_and_delete_are_immediately_visible_and_persistent(tmp_path):
    directory = tmp_path / "nested" / "search"
    with Index(directory) as index:
        index.add(1, "old")
        assert index.search_ids("old") == [1]
        index.upsert(1, "current", title="Manual")
        assert index.search_ids("old") == []
        assert index.search("current")[0].title == "Manual"
        index.upsert_many([(1, "first"), ("1", "current"), (1, "last")])
        assert index.search_ids("first") == []
        assert index.search_ids("last") == [1]
        assert index.search_ids("current") == ["1"]

    with Index(str(directory)) as index:
        assert index.search_ids("current") == ["1"]
        index.delete("1")
        index.delete("1")
        assert index.search_ids("current") == []
    with Index(directory) as index:
        assert index.search_ids("current") == []
        assert index.search_ids("last") == [1]


@pytest.mark.parametrize("payload", [None, "unknown-format"])
def test_incompatible_index_is_rejected_without_rewriting(tmp_path, payload):
    with Index(tmp_path) as index:
        index.add(1, "認証")

    path = tmp_path / "meta.json"
    meta = json.loads(path.read_text())
    if payload is None:
        del meta["payload"]
    else:
        meta["payload"] = payload
    path.write_text(json.dumps(meta))
    before = path.read_bytes()

    with pytest.raises(ValueError, match="incompatible index format"):
        Index(tmp_path)
    assert path.read_bytes() == before


def test_batch_failure_does_not_leak_into_next_commit():
    with Index() as index:
        index.add(1, "original")
        with pytest.raises(ValueError, match="too long"):
            index.upsert_many([(1, "replacement"), ("x" * 70000, "bad")])
        index.add(2, "valid")
        assert index.search_ids("original") == [1]
        assert not index.search("replacement")
        assert index.search_ids("valid") == [2]


def test_ranking_pagination_and_title_highlighting():
    with Index() as index:
        index.upsert_many(
            [
                ("body", "other", "target"),
                ("title", "Target", "other"),
            ]
        )
        hits = index.search("target")
        assert [h.id for h in hits] == index.search_ids("target") == ["title", "body"]
        assert hits[0].score > hits[1].score
        assert hits[0].snippet == "<mark>Target</mark>"
        assert index.search("target", limit=1, offset=1) == hits[1:]
        assert index.search_ids("target", limit=1, offset=1) == ["body"]
        assert index.search("", limit=1) == []
        assert index.search_ids("target", limit=0) == []
        assert index.search_ids("target", offset=100) == []
        with pytest.raises(ValueError):
            index.search("target", limit=-1)
        with pytest.raises(ValueError):
            index.search_ids("target", offset=-1)


def test_concurrent_writes_and_reads():
    with Index() as index, ThreadPoolExecutor(max_workers=3) as pool:

        def write_and_read(i):
            word = f"test{i}"
            index.add(i, word)
            return index.search_ids(word)

        assert list(pool.map(write_and_read, range(6))) == [[i] for i in range(6)]


def test_in_memory_lifetime_and_close():
    with Index() as index:
        index.add("doc", "demo")
    index.close()
    with pytest.raises(ValueError, match="closed"):
        index.search("demo")
    with Index() as other:
        assert not other.search("demo")


def test_normalized_kana_and_single_kanji_aliases():
    with Index() as index:
        index.add("person", "女性が走った")
        assert index.search_ids("はしる") == ["person"]
        assert index.search_ids("じょせい") == ["person"]
        assert index.search_ids("女") == ["person"]
        assert index.search_ids("おんな") == ["person"]
        assert index.search_ids("女優") == []


def test_invalid_records_are_rejected_before_writing():
    with Index() as index:
        with pytest.raises(ValueError, match="expected"):
            index.upsert_many([("a", "sample"), "bad"])
        assert not index.search("sample")
        with pytest.raises(TypeError):
            index.add(True, "body")
        with pytest.raises(ValueError):
            index.add("", "body")
