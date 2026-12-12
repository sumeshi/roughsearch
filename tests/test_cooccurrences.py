import pytest

from roughsearch import Index


def test_cooccurrences_count_each_document_once_across_all_fields():
    with Index() as index:
        index.upsert_many(
            [
                (
                    1,
                    "認証 Python Python API",
                    "認証 API",
                    {"team": "A"},
                    ["API", "GUI"],
                ),
                (2, "認証 Python", "Rust", {"team": "B"}, ["API"]),
                (3, "Python Rust", "認可", {"team": "A"}),
            ]
        )
        expected = [("api", 2), ("python", 2), ("gui", 1), ("rust", 1)]
        assert index.cooccurrences("認証") == expected
        assert index.cooccurrences("にんしょう", limit=2) == expected[:2]
        assert index.cooccurrences("認証", filters={"team": "A"}) == [
            ("api", 1),
            ("gui", 1),
            ("python", 1),
        ]
        assert index.cooccurrences("認証 Python", mode="all") == [
            ("api", 2),
            ("gui", 1),
            ("rust", 1),
        ]
        index.synonyms({"login": ["認証"]})
        assert index.cooccurrences("login") == expected
        assert index.cooccurrences("pyhton", fuzzy=True) == index.cooccurrences("Pyth")
        assert "python" not in dict(index.cooccurrences("pyhton", fuzzy=True))
        assert index.cooccurrences("認証", limit=0) == []
        assert index.cooccurrences("") == []
        assert index.cooccurrences("absent") == []
        with pytest.raises(ValueError, match="limit"):
            index.cooccurrences("認証", limit=-1)


def test_cooccurrences_scan_all_live_matches_and_support_reopen(tmp_path):
    with Index(tmp_path) as index:
        index.upsert_many((i, "猫と魚") for i in range(32))
        index.delete(0)
        index.upsert(1, "猫と犬")
        assert index.cooccurrences("猫", limit=1) == [("魚", 30)]
    with Index(tmp_path, read_only=True) as index:
        assert index.cooccurrences("猫") == [("魚", 30), ("犬", 1)]


def test_cooccurrences_skip_whole_phrase_and_partial_matches():
    with Index() as index:
        index.add(1, "認証トークンの更新")
        assert index.cooccurrences("認証トークン", mode="phrase") == [("更新", 1)]
        assert index.cooccurrences("証ト") == [("更新", 1)]
