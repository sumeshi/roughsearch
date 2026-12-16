import threading

import pytest

pytest.importorskip("duckdb")

from roughsearch.analyzers.en import EnglishAnalyzer
from roughsearch.analyzers.ja_sudachi import (
    JapaneseSudachiAnalyzer,
    _get_tokenizer,
    _hiragana_to_katakana,
    _kanji_aliases,
    _katakana_to_romaji,
    _romaji_from_normalized_form,
    _should_index_morpheme,
    _split_for_sudachi,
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


def test_japanese_analyzer_ascii_fast_path_keeps_common_symbols():
    analyzer = JapaneseSudachiAnalyzer()
    assert analyzer.tokenize("Hello /API World") == ["hello", "/api", "world"]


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


def test_hiragana_to_katakana_basic():
    assert _hiragana_to_katakana("いんど") == "インド"


def test_kanji_aliases_extract_individual_characters():
    assert _kanji_aliases(["女性", "josei"]) == ["女", "性"]


def test_romaji_from_normalized_form_only_for_kana():
    assert _romaji_from_normalized_form("インド") == "indo"
    assert _romaji_from_normalized_form("いんど") == "indo"
    assert _romaji_from_normalized_form("出来る") == ""


def test_japanese_build_search_tokens_weights_non_ascii_more_heavily():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.build_search_tokens("印度", "印度").split()
    assert tokens.count("インド") == 20
    assert tokens.count("indo") == 4


def test_japanese_analyzer_does_not_emit_conjugated_romaji():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    assert "deki" not in analyzer.tokenize("でき")
    assert "okora" not in analyzer.tokenize("起こら")


def test_japanese_analyzer_filters_single_character_noise_tokens():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    assert analyzer.tokenize("ひ") == []
    assert analyzer.tokenize("他") == []


def test_japanese_analyzer_still_emits_romaji_for_kana_normalized_terms():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    assert "indo" in analyzer.tokenize("インド")
    assert "indo" in analyzer.tokenize("いんど")


def test_japanese_analyzer_kana_query_keeps_normalized_kanji_and_romaji():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.normalize_query("おんな")
    assert "女" in tokens
    assert "onna" in tokens


def test_japanese_analyzer_kana_query_avoids_partial_segmentation_tokens():
    pytest.importorskip("sudachipy")
    analyzer = JapaneseSudachiAnalyzer()
    tokens = analyzer.normalize_query("じょせい")
    assert tokens == ["josei"]


def test_japanese_analyzer_reuses_cached_tokenizer():
    pytest.importorskip("sudachipy")
    analyzer1 = JapaneseSudachiAnalyzer()
    analyzer2 = JapaneseSudachiAnalyzer()
    assert analyzer1._tokenizer is analyzer2._tokenizer
    assert analyzer1._tokenizer is _get_tokenizer()


def test_japanese_analyzer_uses_distinct_tokenizer_per_thread():
    pytest.importorskip("sudachipy")
    main_tokenizer = JapaneseSudachiAnalyzer()._tokenizer
    other_thread_tokenizers: list[object] = []

    def load_tokenizer() -> None:
        other_thread_tokenizers.append(JapaneseSudachiAnalyzer()._tokenizer)

    thread = threading.Thread(target=load_tokenizer)
    thread.start()
    thread.join()

    assert other_thread_tokenizers
    assert other_thread_tokenizers[0] is not main_tokenizer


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
