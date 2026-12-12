import json
from collections import Counter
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
        result = query(index, {"q": "ねこ"})
        assert result["total"] == 8
        assert len(result["hits"]) == 5

        def ids(spelling):
            page = query(index, {"q": spelling})
            assert page["total"] == result["total"]
            found = set()
            while True:
                for hit in page["hits"]:
                    assert hit["id"] not in found
                    found.add(hit["id"])
                if page["cursor"] is None:
                    break
                page = query(index, {"q": spelling, "cursor": page["cursor"]})
            assert len(found) == result["total"]
            return found

        expected = ids("ねこ")
        for spelling in ("ネコ", "neko", "ねk"):
            assert ids(spelling) == expected
        assert query(index, {"q": "ねこ", "author": "夏目漱石"})["total"] == 4
        assert result["facets"] == {"夏目漱石": 4, "萩原朔太郎": 4}
        # A matching title must not turn all ten excerpts into hits.
        assert all("猫" in demo["DOCUMENTS"][i][2] for i in expected)
        filtered = query(index, {"q": "ねこ", "author": "中島敦"})
        assert filtered["total"] == 0
        assert filtered["facets"] == {**result["facets"], "中島敦": 0}
        assert query(index, {"q": "青"})["total"] == 10
        polano = query(index, {"q": "いーは", "author": "宮沢賢治"})
        assert len(polano["hits"]) == 2
        assert all(hit["body"] in demo["POLANO"] for hit in polano["hits"])
        for hit in polano["hits"]:
            assert hit["title"] == "ポラーノの広場"
            assert hit["author"] == "宮沢賢治"
            for match in hit["matches"]:
                assert hit["body"][match["start"] : match["end"]] == "イーハトーヴォ"
        with pytest.raises(ValueError):
            query(index, {"q": "文" * 101})


def test_playground_excerpt_sources():
    demo = run_path(str(Path(__file__).parents[1] / "demo" / "server.py"))
    runtime = demo["runtime"]()
    documents = runtime["documents"]
    assert len(documents) == len({body for _, _, body in documents}) == 100
    titles = Counter(title for _, title, _ in documents)
    assert len(titles) == 10 and set(titles.values()) == {10}
    assert {title for _, title, _ in documents[:10]} == set(titles)
    assert {author for author, _, _ in documents[:10]} == {
        b["author"] for b in demo["BOOKS"].values()
    }
    assert set(titles) == set(runtime["sources"])
    for author, title, body in documents:
        source = runtime["sources"][title]
        assert source["author"] == author
        assert source["url"].startswith("https://www.aozora.gr.jp/cards/")
        credits = "\n".join(demo["BOOKS"][title]["credits"])
        assert all(
            field in credits for field in ("底本：", "入力：", "青空文庫作成ファイル")
        )
        assert not any(marker in body for marker in ("※", "《", "》", "［＃", "｜"))


def test_playground_compares_token_spans_and_example_modes():
    demo = run_path(str(Path(__file__).parents[1] / "demo" / "server.py"))
    runtime = demo["runtime"]()
    polano = runtime["examples"][0]
    assert len(polano["text"]) == 259
    assert polano["matches"]["青"] == [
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
        assert list(example["matches"]) == runtime["queries"]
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
            for params, expected in (
                (
                    {"q": "pyhton", "mode": "prefix", "fuzzy": "1"},
                    [["fuzzy", 0, 6, 0.5]],
                ),
                ({"q": "pyhton", "mode": "phrase", "fuzzy": "0"}, []),
                ({"q": "SDK Python", "mode": "phrase", "fuzzy": "0"}, []),
                (
                    {"q": "SDK Python", "mode": "all", "fuzzy": "0"},
                    [["exact", 0, 6, 16.0], ["exact", 7, 10, 16.0]],
                ),
            ):
                url = f"http://127.0.0.1:{server.server_port}/find?" + urlencode(params)
                with urlopen(url, data=b"Python SDK", timeout=10) as response:
                    assert json.load(response)["matches"] == expected
            assert len(lines) == 3
            for line in lines:
                assert line[-1][8] == len(text) - 1
                assert all(text[t[7] : t[8]] == t[0] for t in line)
        finally:
            server.shutdown()
            thread.join()
