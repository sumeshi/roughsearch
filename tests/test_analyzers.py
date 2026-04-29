import pytest

pytest.importorskip("duckdb")

from roughsearch.analyzers.en import EnglishAnalyzer
from roughsearch.analyzers.ja_sudachi import (
    JapaneseSudachiAnalyzer,
    _katakana_to_romaji,
    _split_for_sudachi,
    _should_index_morpheme,
)
from roughsearch.core import inspect_analysis


def test_english_analyzer_tokenizes_basic_text():
    analyzer = EnglishAnalyzer()
    assert analyzer.tokenize("Hello /API World") == ["hello", "/api", "world"]


def test_build_search_tokens_weights_title():
    analyzer = EnglishAnalyzer()
    tokens = analyzer.build_search_tokens("Guide", "search api")
    assert tokens.split().count("guide") == 3


def test_japanese_analyzer_returns_tokens():
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.tokenize("あのイーハトーヴォのすきとおった風")
    assert tokens


def test_japanese_analyzer_keeps_ascii_surface_tokens():
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.tokenize("indo")
    assert "indo" in tokens


def test_should_index_morpheme_filters_particles_and_auxiliary_terms():
    class DummyMorpheme:
        def __init__(self, pos: tuple[str, ...]) -> None:
            self._pos = pos

        def part_of_speech(self) -> tuple[str, ...]:
            return self._pos

    assert _should_index_morpheme(DummyMorpheme(("名詞", "普通名詞", "*", "*", "*", "*"))) is True
    assert _should_index_morpheme(DummyMorpheme(("動詞", "一般", "*", "*", "*", "*"))) is True
    assert _should_index_morpheme(DummyMorpheme(("形容詞", "一般", "*", "*", "*", "*"))) is True
    assert _should_index_morpheme(DummyMorpheme(("助詞", "格助詞", "*", "*", "*", "*"))) is False
    assert _should_index_morpheme(DummyMorpheme(("助動詞", "*", "*", "*", "*", "*"))) is False
    assert _should_index_morpheme(DummyMorpheme(("名詞", "代名詞", "*", "*", "*", "*"))) is False


def test_katakana_to_romaji_basic():
    assert _katakana_to_romaji("ショウコ") == "shouko"
    assert _katakana_to_romaji("ノートルダム") == "nootorudamu"


def test_katakana_to_romaji_handles_sokuon_and_long_vowel():
    assert _katakana_to_romaji("サッカー") == "sakkaa"
    assert _katakana_to_romaji("コーヒー") == "koohii"
    assert _katakana_to_romaji("ヴィオラ") == "viora"


def test_japanese_build_search_tokens_weights_non_ascii_more_heavily():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.build_search_tokens("印度", "印度").split()
    assert tokens.count("インド") == 20
    assert tokens.count("indo") == 4


def test_split_for_sudachi_keeps_chunks_under_limit():
    text = "あ" * 20000
    chunks = _split_for_sudachi(text, max_bytes=1000)
    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert all(len(chunk.encode("utf-8")) <= 1000 for chunk in chunks)


def test_inspect_analysis_returns_weighted_counts_for_english():
    result = inspect_analysis(title="Guide", body="search api", language="en")
    counts = {item["token"]: item["count"] for item in result["search_token_counts"]}
    assert counts["guide"] == 3
    assert counts["search"] == 1
