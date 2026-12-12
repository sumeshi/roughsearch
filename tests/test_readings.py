import pytest

import roughsearch as rs


@pytest.mark.parametrize(
    ("text", "queries"),
    [
        (
            "認証トークン",
            [
                "にんしょうと",
                "にんしょうとーくん",
                "ninshoutookun",
                "ニンショウトークン",
            ],
        ),
        ("佐藤太郎", ["さとうたろう", "satoutarou"]),
        (
            "東京都渋谷区",
            ["とうきょうと", "とうきょうとしぶやく", "toukyoutoshibuyaku"],
        ),
        ("株式会社山田商店", ["yamadashouten", "やまだしょうてん"]),
    ],
)
def test_continuous_readings(text, queries):
    with rs.Index() as index:
        index.add(1, text)
        for q in queries:
            assert index.search_ids(q) == [1], q
            (hit,) = index.search(q)
            assert "<mark>" in hit.snippet
            assert index.suggest(q), q
            assert rs.match(q, text)


def test_continuous_readings_stay_within_a_run():
    with rs.Index() as index:
        index.upsert_many(
            [
                (1, "認証 トークン"),
                (2, "認証。トークン"),
                (3, "認証のトークン"),
                (4, "認証", "トークン"),
                (5, "認証トークン"),
            ]
        )
        for q in ("にんしょうとーくん", "ninshoutookun"):
            assert index.search_ids(q, mode="all") == [5]
            assert index.suggest(q) == ["認証トークン"]
        assert index.search_ids("にんしょうと", mode="all") == []
        assert index.suggest("にんしょ") == ["認証"]


@pytest.mark.parametrize(
    ("word", "spellings"),
    [
        ("認証", ["ninsyou", "ninnshou", "ninnsyou", "にんsh", "にんs"]),
        ("東京", ["tokyo"]),
        ("斎藤", ["saito", "saitou", "斉藤", "齋藤", "齊藤"]),
        ("Python", ["パイソン", "ぱいそん"]),
        ("API", ["えーぴーあい"]),
    ],
)
def test_variants(word, spellings):
    with rs.Index() as index:
        index.add(1, word)
        for q in spellings:
            assert index.search_ids(q) == [1], q
            assert index.suggest(q) == [word], q
            assert index.search(q)[0].snippet == f"<mark>{word}</mark>"
            assert rs.score(q, word) < rs.score(word, word)


@pytest.mark.parametrize("mode", ["prefix", "all", "natural"])
def test_surface_ranking(mode):
    with rs.Index() as index:
        index.upsert_many([(1, "ログインできる"), (2, "ログインできない")])
        for q, expected in [("ログインできない", 2), ("ログインできる", 1)]:
            assert index.search_ids(q, mode=mode)[0] == expected
            assert index.count(q, mode=mode) == 2
            assert rs.score(q, q, mode=mode) > rs.score(q, "ログイン", mode=mode)


def test_variants_can_be_disabled(tmp_path):
    with rs.Index(tmp_path) as index:
        index.upsert_many([(1, "東京"), (2, "Python"), (3, "認証"), (4, "tokyo")])
        assert index.search_ids("tokyo", mode="all") == [4, 1]
    with rs.Index(tmp_path, variants=False) as index:
        assert index.search_ids("tokyo", mode="all") == [4]
        assert index.search_ids("toukyou") == [1]
        for q in ("ぱいそん", "ninnsyou", "にんsh"):
            assert not index.search(q)
            assert not index.suggest(q)
            assert not rs.match(q, "認証 Python", variants=False)


def test_polarity_in_longer_questions_is_specific_to_the_subject():
    docs = ["ログインできる。注文できない。", "ログインできない。注文できる。"]
    with rs.Index() as index:
        index.upsert_many(enumerate(docs))
        for q, winner in [
            ("ログインができません", 1),
            ("ログインできない場合", 1),
            ("ログインできますか？", 0),
            ("注文できない場合の対処法", 0),
        ]:
            assert index.search_ids(q, mode="natural")[0] == winner
            assert rs.score(q, docs[winner], mode="natural") > rs.score(
                q, docs[1 - winner], mode="natural"
            )


def test_split_katakana_names_require_adjacent_readings():
    with rs.Index() as index:
        index.upsert_many([(1, "佐藤太郎"), (2, "佐藤 太郎"), (3, "佐藤", "太郎")])
        assert index.search_ids("サトウタロウ") == [1]
        assert rs.match("サトウタロウ", "佐藤太郎")
        assert not rs.match("サトウタロウ", "佐藤 太郎")


@pytest.mark.parametrize(
    "word", ["佐藤太郎", "東京都渋谷区", "認証トークン", "株式会社山田商店"]
)
def test_continuous_prefixes_do_not_disappear(word):
    with rs.Index() as index:
        index.add(1, word)
        for reading in (rs.romaji(word), rs.hiragana(word)):
            for n in range(2 if reading.isascii() else 1, len(reading) + 1):
                query = reading[:n]
                assert index.search_ids(query) == [1], query
                assert index.suggest(query), query
                assert rs.match(query, word), query


def test_kanji_variants_and_opt_out():
    with rs.Index(variants=False) as index:
        index.add(1, "斎藤")
        assert not index.search("齊藤")
        assert not index.suggest("齊藤")
        assert not rs.match("齊藤", "斎藤", variants=False)
        assert index.search_ids("さいとう") == [1]


@pytest.mark.parametrize(
    "term", ["ログインAPI", "テストAPI", "アクセスID", "カメラUSB", "ひらがなPython"]
)
@pytest.mark.parametrize("variants", [True, False])
def test_mixed_kana_and_english_preserve_literal_terms(term, variants):
    body = term + "の使い方"
    with rs.Index(variants=variants) as index:
        index.upsert_many([(1, body), (2, "APIの設定"), (3, "ログイン")])
        for mode in ("prefix", "all"):
            assert index.search_ids(term, mode=mode) == [1]
            assert rs.rank(
                term, [body, "APIの設定", "ログイン"], mode=mode, variants=variants
            ) == [body]
            assert (
                index.search(term, mode=mode)[0].snippet
                == f"<mark>{term}</mark>の使い方"
            )
        assert index.search_ids("使い方 -" + term) == []


def test_mixed_ime_still_requires_kana_and_accepts_literal_input():
    with rs.Index() as index:
        index.upsert_many([(1, "認証"), (2, "shell"), (3, "にんsho")])
        assert index.search_ids("にんsho") == [3, 1]
        assert rs.match("にんsh", "認証")
        assert not rs.match("にんsh", "shell")


def test_single_dictionary_word_can_have_a_split_katakana_reading(tmp_path):
    csv = tmp_path / "words.csv"
    csv.write_text("検索猫X,サーチキャット\n", encoding="utf-8")
    with rs.Index(user_dict=csv) as index:
        index.add(1, "検索猫Xを使う")
        for q in ["さーちきゃっと", "サーチキャット", "ｻｰﾁｷｬｯﾄ", "saachikyatto"]:
            assert index.suggest(q) == ["検索猫X"]
            for mode in ("prefix", "all"):
                (hit,) = index.search(q, mode=mode)
                assert hit.matches[0].text == "検索猫X"
                assert hit.matches[0].kind == "reading"
                assert rs.match(q, "検索猫X", mode=mode, user_dict=csv)
        assert rs.match("リヨウ", "利用")
