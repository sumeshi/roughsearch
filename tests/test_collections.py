from dataclasses import dataclass
from itertools import combinations

import pytest

import roughsearch as rs


@dataclass
class Record:
    name: str


def test_rank_uses_matcher_without_an_index(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("unexpected index construction")

    monkeypatch.setattr("roughsearch.index.NativeIndex", fail)
    items = ["ニン", "Python", "nin", "ninja", "認証"]
    assert rs.rank("nin", iter(items)) == ["nin", "ninja", "ニン", "認証"]
    assert rs.rank("pyhton", items, fuzzy=True) == ["Python"]
    assert rs.rank("nin", items, mode="all") == ["nin", "ニン"]
    assert rs.rank("", items) == []
    assert rs.rank("nin", items, limit=0) == []
    with pytest.raises(ValueError, match="limit"):
        rs.rank("nin", items, limit=-1)


def test_rank_returns_same_objects_in_stable_order():
    rows = [Record(name) for name in ["東京都", "大阪", "東京駅", "とうきょう"]]
    seen = []

    def key(item):
        seen.append(item)
        return item.name

    matcher = rs.compile("とうきょう")
    results = matcher.rank(iter(rows), key=key, limit=2)
    assert seen == rows
    assert len(results) == 2
    assert results[0] is rows[3] and results[1] is rows[0]
    assert matcher.rank(rows, key=lambda r: r.name) == [rows[3], rows[0], rows[2]]


@pytest.mark.parametrize("fn", [rs.duplicates, rs.compile("x").rank])
def test_collection_input_validation(fn):
    for invalid in ["abc", b"abc", {"name": "abc"}, [1]]:
        with pytest.raises(TypeError):
            fn(invalid)
    with pytest.raises(TypeError, match="key"):
        fn(["a"], key=len)


def test_duplicate_reasons_and_record_indices():
    records = [
        {"name": n} for n in ["", "株式会社山田商店", "山田商店（株）", "ヤマダ商店"]
    ]
    pairs = rs.duplicates(iter(records), key=lambda r: r["name"])
    assert [(p.left_index, p.right_index, p.reason) for p in pairs] == [
        (1, 2, "company"),
        (1, 3, "reading"),
        (2, 3, "reading"),
    ]
    for p in pairs:
        assert p.score == 1
        assert p.left is records[p.left_index] and p.right is records[p.right_index]
    assert not rs.duplicates(["株式会社山田商店", "山田商店"], company_names=False)
    assert not rs.duplicates(["山田商店", "ヤマダ商店"], readings=False)
    assert not rs.duplicates(["佐藤", "砂糖", "AB C", "A BC", " ", ""])


def test_identical_entries_are_distinct_pairs():
    assert rs.duplicates([" ＰＹ ", "py", "py"], threshold=1) == [
        rs.Duplicate(" ＰＹ ", "py", 0, 1, 1, "normalized"),
        rs.Duplicate(" ＰＹ ", "py", 0, 2, 1, "normalized"),
        rs.Duplicate("py", "py", 1, 2, 1, "exact"),
    ]


def test_duplicates_matches_exhaustive_cosine_including_threshold_boundary():
    items = [
        "red",
        "red blue",
        "red blue green",
        "blue red",
        "blue blue green",
        "yellow",
        "green yellow red red",
    ]
    exhaustive = [
        (rs.similarity(a, b), i, j)
        for (i, a), (j, b) in combinations(enumerate(items), 2)
    ]
    for threshold in {0.1, 0.85, 1.0, *(s for s, _, _ in exhaustive if s)}:
        expected = sorted(
            (p for p in exhaustive if p[0] >= threshold),
            key=lambda p: (-p[0], p[1], p[2]),
        )
        pairs = rs.duplicates(items, threshold=threshold, readings=False)
        assert [(p.score, p.left_index, p.right_index) for p in pairs] == expected
        assert all(p.reason == "tokens" for p in pairs)


@pytest.mark.parametrize("threshold", [0, -1, 1.1, float("nan")])
def test_duplicate_threshold(threshold):
    with pytest.raises(ValueError, match="threshold"):
        rs.duplicates([], threshold=threshold)


def test_duplicates_uses_original_spelling_for_dictionary_lookup(tmp_path):
    csv = tmp_path / "terms.csv"
    csv.write_text("検索猫X,サーチキャット\nRoughSearch,ラフサーチ\n", encoding="utf-8")
    names = ["（株）検索猫X", "サーチキャット", "RoughSearch", "ラフサーチ"]
    pairs = rs.duplicates(names, user_dict=csv)
    assert [(p.left_index, p.right_index, p.reason) for p in pairs] == [
        (0, 1, "reading"),
        (2, 3, "reading"),
    ]
    assert not rs.duplicates(["roughsearch", "ラフサーチ"], user_dict=csv)
    assert rs.duplicates(["㈱検索猫X", "検索猫X㍿"])[0].reason == "company"
