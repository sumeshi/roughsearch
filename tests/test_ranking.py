import itertools

from roughsearch import Index


def test_match_tiers_and_pagination():
    with Index() as index:
        # Literal, prefix, reading, reading prefix, and interior 3-gram.
        expected = ["nin", "ninja", "ニン", "認証", "winning"]
        index.upsert_many((text, text) for text in reversed(expected))
        hits = index.search("ＮＩＮ")
        assert [hit.id for hit in hits] == expected
        assert all(a.score > b.score for a, b in itertools.pairwise(hits))
        assert index.search_ids("nin", limit=2, offset=1) == expected[1:3]
        assert index.search("nin", limit=2, offset=3) == hits[3:]


def test_incremental_input_preserves_reading_across_small_kana():
    with Index() as index:
        index.add(1, "OAuth2の認証を設定")
        index.add(2, "承認")
        for spelling, minimum in [("にんしょう", 1), ("ニンショウ", 1), ("ninshou", 2)]:
            for size in range(minimum, len(spelling) + 1):
                query = spelling[:size]
                assert index.search_ids(query) == [1], query
                assert "<mark>認証</mark>" in index.search(query)[0].snippet
        assert index.search_ids("にんし ") == []


def test_kanji_prefix_beats_noninitial_character():
    with Index() as index:
        index.upsert_many([(1, "承認"), (2, "認証"), (3, "認可"), (4, "人数")])
        assert set(index.search_ids("にん")) == {2, 3, 4}
        ids = index.search_ids("認")
        assert set(ids[:2]) == {2, 3}
        assert ids[2:] == [1]
        assert index.search("認")[2].snippet == "承<mark>認</mark>"


def test_gram_can_cross_a_word_boundary_but_not_whitespace():
    with Index() as index:
        index.upsert_many([(1, "認証"), (2, "認証トークン"), (3, "認証 トークン")])
        assert set(index.search_ids("認証ト")) == {2, 3}
        assert set(index.search_ids("認証トー")) == {2, 3}
        (hit,) = index.search("証ト")
        assert hit.id == 2
        assert hit.snippet == "認<mark>証ト</mark>ークン"


def test_only_the_final_unfinished_word_expands():
    with Index() as index:
        index.upsert_many(
            [(1, "OAuth認証"), (2, "OAuth2認証"), (3, "OAuth接続"), (4, "認証")]
        )
        assert index.search_ids("oauth nin") == [1]
        assert index.search_ids("OAuth2 にん") == [2]
        assert index.search_ids("oau nin") == []
        assert index.search_ids("oauth nin ") == []
        assert index.search_ids("oauth ninshou ") == [1]
        assert index.search_ids("   ") == []


def test_multiple_signals_help_without_overpowering_a_better_tier():
    with Index() as index:
        index.upsert_many(
            [
                ("word", "nin"),
                ("word+reading", "nin 認証"),
                ("title+body", "nin", "nin"),
                ("prefixes", "ninja", "ninja 忍者 認証 winning"),
            ]
        )
        assert index.search_ids("nin") == [
            "title+body",
            "word+reading",
            "word",
            "prefixes",
        ]


def test_repeated_prefix_in_a_field_scores_higher():
    with Index() as index:
        index.upsert_many([("one", "認証"), ("two", "認証 認識")])
        assert index.search_ids("nin") == ["two", "one"]
        assert index.search_ids("認") == ["two", "one"]


def test_long_prefix_is_not_limited_to_the_first_dictionary_terms():
    with Index() as index:
        index.upsert_many((i, f"engineer{i:03}") for i in range(100))
        assert set(index.search_ids("engineer", limit=110)) == set(range(100))
        assert index.search_ids("engineer099") == [99]
        assert index.search_ids("engineer ") == []


def test_partial_highlight_preserves_source_and_escapes_html():
    with Index() as index:
        index.add("doc", "<b>Ｐｙｔｈｏｎ</b>")
        assert (
            index.search("pyth")[0].snippet
            == "&lt;b&gt;<mark>Ｐｙｔｈｏｎ</mark>&lt;/b&gt;"
        )
        assert (
            index.search("yth")[0].snippet
            == "&lt;b&gt;Ｐ<mark>ｙｔｈ</mark>ｏｎ&lt;/b&gt;"
        )


def test_new_terms_follow_updates_and_deletes_on_disk(tmp_path):
    with Index(tmp_path) as index:
        index.add(1, "認証")
        assert index.search_ids("nin") == [1]
        index.upsert(1, "Python")
        assert not index.search_ids("nin")
    with Index(tmp_path) as index:
        assert index.search_ids("pyth") == [1]
        assert index.search_ids("yth") == [1]
        index.delete(1)
        assert not index.search_ids("yth")
        assert not index.search("pyth")
