import pytest

import roughsearch as rs


def test_one_off_preserves_items_and_duplicates():
    docs = ["OAuth2の認証について", "パスワードの変更方法", "二段階認証の設定"]
    assert set(rs.search("にんしょう", iter(docs))) == {docs[0], docs[2]}
    assert rs.search("Rust", ["Rust", "Rust"]) == ["Rust", "Rust"]
    articles = [
        {"title": "Python", "description": "intro", "id": 3},
        {"title": "Intro", "description": "Python", "id": 10},
        {"title": "Setup", "description": None, "body": "Python"},
    ]
    results = rs.search("python", articles, fields=["title", "description"])
    assert results == articles[:2]
    assert results[0] is articles[0]
    assert rs.search("pyhton", articles, fuzzy=True, limit=1) == [articles[0]]
    assert rs.search("foo", []) == []
    with pytest.raises(TypeError):
        rs.search("x", "xyz")
    with pytest.raises(ValueError):
        rs.search("x", articles, fields="title")


def test_explicit_prefix_all_any_and_exclusion():
    with rs.Index() as index:
        index.upsert_many(
            [(1, "OAuth 認証"), (2, "OAuth2 認証"), (3, "OAuth 手順"), (4, "認証")]
        )
        assert set(index.search_ids("oauth", mode="prefix")) == {1, 2, 3}
        assert set(index.search_ids("oauth", mode="all")) == {1, 3}
        assert index.search_ids("OAuth 認証", mode="all") == [1]
        assert set(index.search_ids("OAuth 認証", mode="any")) == {1, 2, 3, 4}
        assert index.search_ids("OAuth 認証", mode="any")[0] == 1
        assert index.search_ids("OAuth -認証") == [3]
        assert index.search_ids("OAuth 認証 -OAuth2", mode="any")[0] == 1
        assert index.count("-認証") == 0
        with pytest.raises(ValueError, match="mode"):
            index.search("OAuth", mode="bad")


def test_phrase_requires_order_adjacency_and_same_field():
    with rs.Index() as index:
        index.upsert_many(
            [
                (1, "Python   REST API"),
                (2, "API REST Python"),
                (3, "Python", "REST API"),
                (4, "Python REST library API"),
                (5, "認証トークンの更新"),
                (6, "認証のトークンを更新"),
            ]
        )
        (hit,) = index.search("Ｐｙｔｈｏｎ REST API", mode="phrase")
        assert hit.id == 1 and hit.snippet == "<mark>Python   REST API</mark>"
        assert index.search_ids("認証トークン", mode="phrase") == [5]
        assert index.search_ids("認証のトークン", mode="phrase") == [6]
        assert index.count("Python", mode="phrase") == 4
        assert index.count("   ", mode="phrase") == 0
        assert index.explain("REST API", 3, mode="phrase").matches[0].kind == "phrase"
        with pytest.raises(ValueError):
            index.search("REST", mode="phrase", fuzzy=True)


def test_natural_question_and_important_rare_terms():
    with rs.Index() as index:
        index.upsert_many(
            [
                (1, "OAuth2の認証トークンを更新する"),
                (2, "認証の手順"),
                (3, "トークンの期限を確認する"),
                (4, "refresh an API token"),
                (5, "API key"),
                (6, "API examples"),
                (7, "refresh"),
            ]
        )
        q = "認証トークンを更新する方法を教えてください"
        assert index.search(q) == []
        assert index.search_ids(q, mode="natural")[0] == 1
        assert (
            index.search_ids("How do I refresh my API token?", mode="natural")[0] == 4
        )
        assert index.search_ids("refresh API", mode="natural") == [4, 7, 5, 6]
        assert index.search_ids("How do I", mode="natural") == []
        assert index.search_ids("認証の方法 -OAuth2", mode="natural") == [2]


def test_filters_before_paging_and_count_typed_values(tmp_path):
    meta = {
        "category": "docs",
        "rev": 1,
        "published": True,
        "null": None,
        "x:y": "日 本",
    }
    with rs.Index(tmp_path) as index:
        index.upsert_many(
            (i, "認証", "認証", {"category": "excluded"}) for i in range(25)
        )
        index.add("doc", "認証", metadata=meta)
        index.add("alt", "認証", metadata={"category": "docs", "rev": "1"})
        filters = {"category": "docs", "rev": 1}
        assert index.search_ids("認証", limit=1, filters=filters) == ["doc"]
        assert index.count("認証") == 27
        assert index.count("認証", filters={"category": "docs"}) == 2
        assert not index.count("認証", filters={"rev": True})
        assert index.count("認証", filters={"null": None}) == 1
        assert not index.count("認証", filters={"missing": None})
        hit = index.search("認証", filters=meta)[0]
        assert hit.metadata == meta
        assert index.explain("認証", "doc", filters=meta).score == pytest.approx(
            hit.score
        )
        assert index.explain("認証", "alt", filters=meta) is None
        with pytest.raises(TypeError):
            index.add("bad", "topic", metadata={"nested": {}})
        with pytest.raises(ValueError):
            index.add("bad", "topic", metadata={"n": float("nan")})
    with rs.Index(tmp_path) as index:
        assert index.search("認証", filters=meta)[0].metadata == meta
        index.upsert("doc", "認証")
        assert not index.search_ids("認証", filters=meta)


def test_fuzzy_typo_cost_and_highlighting():
    with rs.Index() as index:
        index.upsert_many([(1, "Python"), (2, "Pyhton"), (3, "Pythons"), (4, "API")])
        assert index.search_ids("pyhton") == [2]
        assert index.search_ids("pyhton", fuzzy=True) == [2, 1]
        for q in ["pyhton", "pthon", "pythxon", "pytxon"]:
            reason = index.explain(q, 1, mode="all", fuzzy=True)
            assert reason.matches[0].kind == "fuzzy"
            assert reason.matches[0].text == "Python"
        assert index.search("pyhton", fuzzy=True)[1].snippet == "<mark>Python</mark>"
        assert not index.search_ids("AP", mode="all", fuzzy=True)
        assert index.search_ids("python", fuzzy=True)[0] == 1


def test_synonyms_are_directional_replaceable_and_not_recursive():
    with rs.Index() as index:
        index.upsert_many(
            [(1, "PC"), (2, "パソコン"), (3, "computer"), (4, "personal computer")]
        )
        index.synonyms(
            {"PC": ["パソコン", "personal computer"], "パソコン": ["computer"]}
        )
        ids = index.search_ids("ｐｃ")
        assert ids[0] == 1 and set(ids[1:]) == {2, 4}
        assert index.explain("PC", 2).matches[0].kind == "synonym"
        assert index.search_ids("computer -pc") == [3]
        index.synonyms({})
        assert index.search_ids("pc") == [1]
        with pytest.raises(TypeError):
            index.synonyms({"pc": "パソコン"})


def test_suggestions_use_live_document_frequency_and_filters(tmp_path):
    with rs.Index(tmp_path) as index:
        index.upsert_many(
            [
                (1, "認証", "認証", {"team": 1}),
                (2, "", "認証", {"team": 2}),
                (3, "", "認識", {"team": 2}),
                (4, "", "Python", {"team": 2}),
            ]
        )
        for prefix in ("認", "にん", "ニン", "NIN"):
            assert index.suggest(prefix) == ["認証", "認識"]
        assert index.suggest("にんしょ") == ["認証"]
        assert index.suggest("NIN", filters={"team": 1}) == ["認証"]
        assert index.suggest("Ｐｙ") == ["Python"]
        assert not index.suggest("") and not index.suggest("認", 0)
        index.delete(1)
        index.add(2, "Rust")
        assert index.suggest("認") == ["認識"]
        assert not index.suggest("nin", filters={"team": 1})
    with rs.Index(tmp_path, read_only=True) as index:
        assert index.suggest("nin") == ["認識"]


def test_similar_uses_source_keywords_and_excludes_self():
    with rs.Index() as index:
        index.upsert_many(
            [
                (1, "OAuth2", "認証トークンの更新", {"tag": "docs"}),
                ("1", "OAuth2", "認証トークンの確認", {"tag": "docs"}),
                ("other", "", "認証", {"tag": "other"}),
                ("none", "Python"),
            ]
        )
        assert [h.id for h in index.similar(1)] == ["1", "other"]
        assert [h.id for h in index.similar(1, filters={"tag": "other"})] == ["other"]
        assert index.similar("none") == []
        index.delete(1)
        with pytest.raises(KeyError):
            index.similar(1)


@pytest.mark.parametrize(
    ("q", "kind"),
    [
        ("認証", "exact"),
        ("認", "prefix"),
        ("にんしょう", "reading"),
        ("nin", "reading_prefix"),
        ("証ト", "partial"),
    ],
)
def test_explain_uses_same_ranking_and_fields(q, kind):
    with rs.Index() as index:
        index.add(1, "認証トークン", title="認証トークン")
        explanation = index.explain(q, 1)
        assert explanation.score == pytest.approx(index.search(q)[0].score)
        assert {m.field for m in explanation.matches} == {"title", "body"}
        assert {m.kind for m in explanation.matches} == {kind}
        assert index.explain("no-match", 1) is None
        assert index.explain(q, 2) is None


def test_synonyms_inside_japanese_and_incomplete_expansions():
    with rs.Index() as index:
        index.upsert_many(
            [
                (1, "パソコンの設定"),
                (2, "PC for personal use"),
                (3, "personal", "computer"),
            ]
        )
        index.synonyms({"PC": ["パソコン", "personal computer"]})
        assert index.search_ids("PCの設定") == [1]
        assert [m.text for m in index.explain("PC", 2).matches] == ["PC"]
        assert len(index.explain("PC", 3).matches) == 2


def test_natural_supports_standalone_readings():
    with rs.Index() as index:
        index.add(1, "OAuth2 認証")
        assert index.search_ids("にんしょう の 方法", mode="natural") == [1]
        assert index.search_ids("ninshou", mode="natural") == [1]
