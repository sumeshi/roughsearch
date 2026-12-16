import itertools
from html import escape

import pytest

import roughsearch as rs


def test_matcher_does_not_open_index(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("unexpected index construction")

    monkeypatch.setattr("roughsearch.index.NativeIndex", fail)
    text = "OAuth2の認証について"
    compiled = rs.compile("にんしょう")
    assert rs.match("にんしょう", text)
    assert compiled.match(text)
    assert compiled.score(text) == rs.score("にんしょう", text) > 0
    assert (
        compiled.highlight(text)
        == rs.highlight("にんしょう", text)
        == "OAuth2の<mark>認証</mark>について"
    )
    assert not compiled.match("Python")
    assert compiled.score("Python") == 0
    assert compiled.matches("Python") == ()
    assert compiled.highlight("<em> &") == escape("<em> &")


@pytest.mark.parametrize(
    ("q", "text", "mode", "expected"),
    [
        ("にんしょう", "認証", "prefix", True),
        ("証ト", "認証トークン", "prefix", True),
        ("にんしょ ", "認証", "prefix", False),
        ("OAuth -認証", "OAuth 認証", "prefix", False),
        ("-認証", "OAuth", "prefix", False),
        ("OAuth -認証", "OAuth 設定", "all", True),
        ("OAuth 認証", "OAuth 認可", "all", False),
        ("OAuth 認証", "OAuth 認可", "any", True),
        ("Python API", "Python   API", "phrase", True),
        ("Python API", "API Python", "phrase", False),
        ("認証の方法を教えてください", "認証トークン", "natural", True),
        ("How do I", "How do I", "natural", False),
        ("", "日本語", "prefix", False),
    ],
)
def test_direct_eligibility(q, text, mode, expected):
    matcher = rs.compile(q, mode=mode)
    assert matcher.match(text) is expected
    assert bool(matcher.matches(text)) is expected
    assert ("<mark>" in matcher.highlight(text)) is expected
    with rs.Index() as index:
        index.add(1, text)
        assert bool(index.search(q, mode=mode)) is expected


def test_fuzzy_and_direct_tiers():
    assert rs.match("pyhton", "Python", fuzzy=True)
    assert not rs.match("pyhton", "Python")
    with pytest.raises(ValueError):
        rs.compile("query", mode="phrase", fuzzy=True)
    scores = [
        rs.score("nin", text)
        for text in ["nin", "ninja", "ニン", "認証", "winning", "Python"]
    ]
    assert all(a > b for a, b in itertools.pairwise(scores))


def test_each_match_has_its_own_weight_before_document_ranking():
    text = "🍣 青、青い。"
    matcher = rs.compile("青")
    assert [(m.text, m.kind, m.score) for m in matcher.matches(text)] == [
        ("青", "exact", 16.0),
        ("青い", "prefix", 8.0),
    ]
    assert matcher.score(text) == 16.0
    assert [m.score for m in rs.compile("あお").matches(text)] == [4.0, 2.0]
    assert rs.compile("証ト").matches("認証トークン")[0].score == 1.0
    with rs.Index() as index:
        index.add(1, text)
        (hit,) = index.search("青")
        assert [m.score for m in hit.matches] == [16.0, 8.0]
        assert hit.matches == index.explain("青", 1).matches


def test_unicode_spans_full_text_and_short_snippet():
    text = "🍣<b>Ｐｙｔｈｏｎ</b> " + "本文 " * 90 + "Ｐｙｔｈｏｎ &"
    matcher = rs.compile("pyth")
    found = matcher.matches(text)
    assert len(found) == 2
    assert found[0].start == 4
    assert all(
        m.field == "text" and text[m.start : m.end] == m.text == "Ｐｙｔｈｏｎ"
        for m in found
    )
    full = matcher.highlight(text)
    assert full.startswith("🍣&lt;b&gt;<mark>Ｐｙｔｈｏｎ</mark>&lt;/b&gt;")
    assert full.endswith("<mark>Ｐｙｔｈｏｎ</mark> &amp;")
    with rs.Index() as index:
        index.add(1, text, title="🐍 Python", tags=["製品", "Python"])
        (hit,) = index.search("pyth")
        assert len(hit.snippet) < len(full)
        assert hit.matches == index.explain("pyth", 1).matches
        values = {"body": text, "title": hit.title, "tags": "\n".join(hit.tags)}
        assert {m.field for m in hit.matches} == set(values)
        for m in hit.matches:
            assert values[m.field][m.start : m.end] == m.text


def test_multiple_and_nearby_words_score_higher():
    q = "Python API"
    docs = [
        "Python API",
        "Python REST API",
        "Python with several library calls API",
        "API then a long gap before Python",
    ]
    with rs.Index() as index:
        index.upsert_many(enumerate(docs))
        assert index.search_ids(q) == [0, 1, 2, 3]
    scores = [rs.score(q, d) for d in docs]
    assert all(a > b for a, b in itertools.pairwise(scores))
    assert rs.score(q, "Python API", mode="any") > rs.score(q, "Python", mode="any")
