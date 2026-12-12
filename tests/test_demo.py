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
