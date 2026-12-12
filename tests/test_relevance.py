"""Small, reviewable relevance judgments for mixed-language search."""

import json
from pathlib import Path

import pytest

from roughsearch import Index

DATA = json.loads(
    (Path(__file__).parents[1] / "benchmarks" / "relevance.json").read_text(
        encoding="utf-8"
    )
)


@pytest.fixture(scope="module")
def corpus():
    with Index() as index:
        index.upsert_many(DATA["documents"])
        yield index


@pytest.mark.parametrize("case", DATA["queries"], ids=lambda case: case["query"])
def test_relevance_at_top(corpus, case):
    query = case["query"]
    options = case.get("options", {})
    ids = corpus.search_ids(query, limit=5, **options)
    expected = set(case["relevant"])
    assert set(ids[: len(expected)]) == expected
    for lower in case.get("below", []):
        assert lower in ids[len(expected) :]
    assert [hit.id for hit in corpus.search(query, limit=5, **options)] == ids
    assert len(ids) == min(5, corpus.count(query, **options))
