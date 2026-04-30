import pytest

pytest.importorskip("duckdb")
pytest.importorskip("sudachipy")

from roughsearch.analyzers.base import Analyzer
from roughsearch.analyzers.en import EnglishAnalyzer
from roughsearch.analyzers.ja_sudachi import JapaneseSudachiAnalyzer
from roughsearch.search.highlight import make_snippet


def test_make_snippet_highlights_ascii_matches():
    analyzer = EnglishAnalyzer()
    snippet = make_snippet("Guide for search api usage", ["search"], analyzer)
    assert "<mark>search</mark>" in snippet


def test_make_snippet_highlights_japanese_surface_from_romaji_query():
    analyzer = JapaneseSudachiAnalyzer()
    snippet = make_snippet("印度は広い。", ["indo"], analyzer)
    assert "<mark>印度</mark>" in snippet


def test_make_snippet_anchors_to_japanese_surface_from_romaji_query():
    analyzer = JapaneseSudachiAnalyzer()
    body = "前置き" * 30 + "印度は広い。" + "後続" * 30
    snippet = make_snippet(body, ["indo"], analyzer, size=20)
    assert "<mark>印度</mark>" in snippet


def test_make_snippet_uses_literal_fast_path_before_analyzer_spans():
    class DummyAnalyzer(Analyzer):
        language = "en"

        def tokenize(self, text: str) -> list[str]:
            return [text.lower()]

        def find_term_spans(self, text: str, terms: list[str]) -> list[tuple[int, int]]:
            raise AssertionError("literal fast path should skip analyzer span lookup")

    snippet = make_snippet("Guide for search api usage", ["search"], DummyAnalyzer())
    assert "<mark>search</mark>" in snippet


def test_make_snippet_limits_analyzer_fallback_to_preview_window():
    captured: list[str] = []

    class DummyAnalyzer(Analyzer):
        language = "en"

        def tokenize(self, text: str) -> list[str]:
            return [text.lower()]

        def find_term_spans(self, text: str, terms: list[str]) -> list[tuple[int, int]]:
            captured.append(text)
            return []

    body = "a" * 1000
    snippet = make_snippet(body, ["missing"], DummyAnalyzer(), size=40)
    assert snippet.endswith("...")
    assert captured[0] == "a" * 200
