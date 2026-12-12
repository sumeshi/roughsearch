from pathlib import Path
from runpy import run_path

import pytest


def test_playground_queries_real_index():
    demo = run_path(str(Path(__file__).parents[1] / "demo" / "server.py"))
    query = demo["run_query"]
    with demo["build_index"]() as index:
        result = query(index, {"q": "にんしょう"})
        assert result["total"] > len(result["hits"]) == 5
        first = {hit["id"] for hit in result["hits"]}
        for spelling in ("認証", "ninshou", "にんsh"):
            page = query(index, {"q": spelling})
            assert page["total"] == result["total"]
            assert first == {hit["id"] for hit in page["hits"]}
        second = query(index, {"q": "にんしょう", "cursor": result["cursor"]})
        assert first.isdisjoint(hit["id"] for hit in second["hits"])
        assert len(second["hits"]) + len(first) == result["total"]
        assert (
            query(index, {"q": "にんしょう", "category": "FAQ"})["total"]
            == result["facets"]["FAQ"]
        )
        assert query(index, {"q": "さとうたろう"})["hits"][0]["title"] == "佐藤太郎"
        filtered = query(index, {"q": "佐藤", "category": "FAQ"})
        assert filtered["total"] == 0
        assert filtered["facets"] == {"連絡先": 1, "FAQ": 0}
        with pytest.raises(ValueError):
            query(index, {"q": "文" * 101})


def test_playground_compares_token_spans_and_example_modes():
    demo = run_path(str(Path(__file__).parents[1] / "demo" / "server.py"))
    runtime = demo["runtime"]()
    primary = runtime["examples"][0]["tokens"]
    assert [len(line) for line in primary] == [9, 8, 7]
    assert [t[0] for t in primary[0]][:2] == ["東京", "都"]
    assert primary[1][0][0] == "東京都"
    assert primary[2][2][0] == "検索エンジン"
    for example in runtime["examples"]:
        for line in example["tokens"]:
            for token in line:
                assert example["text"][token[7] : token[8]] == token[0]
    text = "🍣 東京都の OAuth2 認証"
    for line in demo["analyze"](text):
        assert any(t[0] == "OAuth2" and t[4] == "識別子" for t in line)
        assert all(text[t[7] : t[8]] == t[0] for t in line)
    assert demo["analyze"]("") == [[], [], []]
    with pytest.raises(ValueError):
        demo["analyze"]("文" * 501)
