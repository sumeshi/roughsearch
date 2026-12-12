import json
from pathlib import Path
from runpy import run_path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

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
    polano = runtime["examples"][0]
    assert len(polano["text"]) == 259
    assert runtime["findExamples"]["青"] == [
        ("exact", 29, 30, 16.0),
        ("prefix", 186, 188, 8.0),
    ]
    assert demo["find_matches"]("🍣 認証トークン", "証ト") == [("partial", 3, 5, 1.0)]
    with pytest.raises(ValueError):
        demo["find_matches"]("", "a" * 101)
    assert "\n　また" in polano["text"]
    assert [len(line) for line in polano["tokens"]] == [139, 137, 137]
    assert polano["tokens"][0][1][0] == "イーハトーヴォ"
    assert polano["tokens"][0][1][7:] == (2, 9)
    primary = runtime["examples"][1]["tokens"]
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
    assert runtime["maxCharacters"] == 20_000
    with pytest.raises(ValueError):
        demo["analyze"]("文" * (runtime["maxCharacters"] + 1))


def test_playground_analyzes_long_japanese_post():
    demo = run_path(str(Path(__file__).parents[1] / "demo" / "server.py"))
    text = (demo["POLANO"] + "\n") * 30
    with demo["Server"](("127.0.0.1", 0), demo["Handler"]) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/analyze"
            with urlopen(url, data=text.encode("utf-8"), timeout=10) as response:
                lines = json.load(response)["tokens"]
            url = f"http://127.0.0.1:{server.server_port}/find?" + urlencode(
                {"q": "モリ"}
            )
            with urlopen(url, data=text.encode("utf-8"), timeout=10) as response:
                matches = json.load(response)["matches"]
            assert len(matches) == 60
            assert [(text[a:b], score) for _, a, b, score in matches] == [
                ("森", 4.0),
                ("モリーオ", 8.0),
            ] * 30
            assert len(lines) == 3
            for line in lines:
                assert line[-1][8] == len(text) - 1
                assert all(text[t[7] : t[8]] == t[0] for t in line)
        finally:
            server.shutdown()
            thread.join()
