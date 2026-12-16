from __future__ import annotations

import re
import threading
import unicodedata
from collections.abc import Iterable

from roughsearch.analyzers.base import Analyzer

try:
    from sudachipy import Dictionary, Morpheme, SplitMode, Tokenizer  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional dependency fallback
    Dictionary = None
    SplitMode = None

JA_FALLBACK_RE = re.compile(r"[\w一-龠ぁ-んァ-ヶー]+")
_KANA_ONLY_RE = re.compile(r"^[ぁ-んァ-ヶー]+$")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_./:-]{2,}")
_SUDACHI_MAX_BYTES = 48_000
_INDEX_POS = {"名詞", "動詞", "形容詞"}
_EXCLUDED_NOUN_SUBPOS = {"代名詞", "非自立可能", "助動詞語幹"}
_MIN_TOKEN_LEN = 2
_DICTIONARY_CACHE: Dictionary | None = None
_TOKENIZER_LOCAL = threading.local()
_KA2RO: dict[str, str] = {
    "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o",
    "カ": "ka", "キ": "ki", "ク": "ku", "ケ": "ke", "コ": "ko",
    "サ": "sa", "シ": "shi", "ス": "su", "セ": "se", "ソ": "so",
    "タ": "ta", "チ": "chi", "ツ": "tsu", "テ": "te", "ト": "to",
    "ナ": "na", "ニ": "ni", "ヌ": "nu", "ネ": "ne", "ノ": "no",
    "ハ": "ha", "ヒ": "hi", "フ": "fu", "ヘ": "he", "ホ": "ho",
    "マ": "ma", "ミ": "mi", "ム": "mu", "メ": "me", "モ": "mo",
    "ヤ": "ya", "ユ": "yu", "ヨ": "yo",
    "ラ": "ra", "リ": "ri", "ル": "ru", "レ": "re", "ロ": "ro",
    "ワ": "wa", "ヲ": "wo", "ン": "n",
    "ガ": "ga", "ギ": "gi", "グ": "gu", "ゲ": "ge", "ゴ": "go",
    "ザ": "za", "ジ": "ji", "ズ": "zu", "ゼ": "ze", "ゾ": "zo",
    "ダ": "da", "ヂ": "ji", "ヅ": "zu", "デ": "de", "ド": "do",
    "バ": "ba", "ビ": "bi", "ブ": "bu", "ベ": "be", "ボ": "bo",
    "パ": "pa", "ピ": "pi", "プ": "pu", "ペ": "pe", "ポ": "po",
    "キャ": "kya", "キュ": "kyu", "キョ": "kyo",
    "シャ": "sha", "シュ": "shu", "ショ": "sho",
    "チャ": "cha", "チュ": "chu", "チョ": "cho",
    "ニャ": "nya", "ニュ": "nyu", "ニョ": "nyo",
    "ヒャ": "hya", "ヒュ": "hyu", "ヒョ": "hyo",
    "ミャ": "mya", "ミュ": "myu", "ミョ": "myo",
    "リャ": "rya", "リュ": "ryu", "リョ": "ryo",
    "ギャ": "gya", "ギュ": "gyu", "ギョ": "gyo",
    "ジャ": "ja", "ジュ": "ju", "ジョ": "jo",
    "ビャ": "bya", "ビュ": "byu", "ビョ": "byo",
    "ピャ": "pya", "ピュ": "pyu", "ピョ": "pyo",
    "ヴァ": "va", "ヴィ": "vi", "ヴェ": "ve", "ヴォ": "vo",
    "ヴ": "vu",
}


def _is_kanji(char: str) -> bool:
    return "一" <= char <= "龠"


def _kanji_aliases(tokens: list[str]) -> list[str]:
    aliases: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token.isascii() or len(token) <= 1:
            continue
        for char in token:
            if not _is_kanji(char) or char in seen:
                continue
            seen.add(char)
            aliases.append(char)
    return aliases


def _katakana_to_romaji(text: str) -> str:
    result: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "ッ":
            next_romaji = ""
            if i + 2 < len(text):
                next_romaji = _KA2RO.get(text[i + 1] + text[i + 2], "") or _KA2RO.get(text[i + 1], "")
            elif i + 1 < len(text):
                next_romaji = _KA2RO.get(text[i + 1], "")
            if next_romaji:
                result.append(next_romaji[0])
            i += 1
            continue
        if text[i] == "ー":
            if result:
                vowels = "aeiou"
                trailing = next((c for c in reversed(result[-1]) if c in vowels), "")
                if trailing:
                    result.append(trailing)
            i += 1
            continue
        if i + 1 < len(text):
            two = _KA2RO.get(text[i] + text[i + 1])
            if two is not None:
                result.append(two)
                i += 2
                continue
        one = _KA2RO.get(text[i])
        if one is not None:
            result.append(one)
        else:
            result.append(text[i].lower())
        i += 1
    return "".join(result)


def _hiragana_to_katakana(text: str) -> str:
    return "".join(chr(ord(char) + 0x60) if "ぁ" <= char <= "ゖ" else char for char in text)


def _romaji_from_normalized_form(normalized_form: str) -> str:
    if not normalized_form or not _KANA_ONLY_RE.fullmatch(normalized_form):
        return ""
    return _katakana_to_romaji(_hiragana_to_katakana(normalized_form))


def _compute_romaji(norm: str, surface: str, reading_form: str) -> str:
    # kana-only normalized_form (e.g. "インド") → convert directly; no conjugation ambiguity
    if _KANA_ONLY_RE.fullmatch(norm):
        return _katakana_to_romaji(_hiragana_to_katakana(norm))
    # kanji word in dictionary form (surface == norm, e.g. "暴力") → reading_form is correct
    if norm == surface:
        return _katakana_to_romaji(reading_form)
    # conjugated form (surface "し" ≠ norm "為る") → reading_form gives the surface reading,
    # not the dictionary reading; skip romaji to avoid index/query mismatch
    return ""


def _normalized_kana_query_token(tokenizer: Tokenizer | None, mode: SplitMode | None, query: str) -> str | None:
    if tokenizer is None:
        return None
    normalized = unicodedata.normalize("NFKC", query).lower()
    all_morphemes: list[Morpheme] = []
    for chunk in _split_for_sudachi(normalized):
        all_morphemes.extend(tokenizer.tokenize(chunk, mode))
    if len(all_morphemes) != 1:
        return None
    morpheme = all_morphemes[0]
    if not _should_index_morpheme(morpheme):
        return None
    norm = morpheme.normalized_form().strip().lower()
    surface = morpheme.surface().strip().lower()
    token = norm or surface
    if not token:
        return None
    return token


def _get_dictionary() -> Dictionary | None:
    global _DICTIONARY_CACHE
    if _DICTIONARY_CACHE is None and Dictionary is not None:
        _DICTIONARY_CACHE = Dictionary(dict="full")
    return _DICTIONARY_CACHE


def _get_tokenizer() -> Tokenizer | None:
    tokenizer = getattr(_TOKENIZER_LOCAL, "tokenizer", None)
    if tokenizer is not None:
        return tokenizer
    dictionary = _get_dictionary()
    if dictionary is None:
        return None
    tokenizer = dictionary.tokenizer()
    _TOKENIZER_LOCAL.tokenizer = tokenizer
    return tokenizer


def _split_for_sudachi(text: str, max_bytes: int = _SUDACHI_MAX_BYTES) -> list[str]:
    if len(text.encode("utf-8")) <= max_bytes:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_bytes = 0
    for char in text:
        char_bytes = len(char.encode("utf-8"))
        if current and current_bytes + char_bytes > max_bytes:
            chunks.append("".join(current))
            current = [char]
            current_bytes = char_bytes
            continue
        current.append(char)
        current_bytes += char_bytes
    if current:
        chunks.append("".join(current))
    return chunks


def _should_index_morpheme(morpheme: object) -> bool:
    part_of_speech = getattr(morpheme, "part_of_speech", lambda: ())()
    if not part_of_speech:
        return False
    major = part_of_speech[0]
    subpos = part_of_speech[1] if len(part_of_speech) > 1 else ""
    if major not in _INDEX_POS:
        return False
    return not (major == "名詞" and subpos in _EXCLUDED_NOUN_SUBPOS)


class JapaneseSudachiAnalyzer(Analyzer):
    language = "ja"

    def __init__(self) -> None:
        self._mode = SplitMode.A if SplitMode else None

    @property
    def is_available(self) -> bool:
        return _get_dictionary() is not None

    @property
    def _tokenizer(self) -> Tokenizer | None:
        return _get_tokenizer()

    def tokenize(self, text: str) -> list[str]:
        normalized = unicodedata.normalize("NFKC", text).lower()
        if normalized.isascii():
            return [token for token in _ASCII_TOKEN_RE.findall(normalized) if len(token) >= _MIN_TOKEN_LEN]
        tokenizer = self._tokenizer
        if tokenizer is None:
            return [token for token in JA_FALLBACK_RE.findall(normalized) if token]
        tokens: list[str] = []
        for chunk in _split_for_sudachi(normalized):
            for morpheme in tokenizer.tokenize(chunk, self._mode):
                if not _should_index_morpheme(morpheme):
                    continue
                norm = morpheme.normalized_form().strip().lower()
                surface = morpheme.surface().strip().lower()
                token = norm or surface
                if len(token) < _MIN_TOKEN_LEN:
                    continue
                tokens.append(token)
                reading_romaji = _compute_romaji(norm, surface, morpheme.reading_form().strip())
                if len(reading_romaji) >= _MIN_TOKEN_LEN and reading_romaji != token:
                    tokens.append(reading_romaji)
        return tokens

    def normalize_query(self, query: str) -> list[str]:
        normalized = unicodedata.normalize("NFKC", query).strip().lower()
        if len(normalized) == 1 and not normalized.isascii():
            return [normalized]
        # All-kana query (no kanji, no spaces): convert directly to romaji.
        # Sudachi may segment hiragana differently from kanji equivalents
        # ("じょせい" → "じょ"(OOV) + "せい" instead of "女性"),
        # causing mismatches against the indexed romaji token ("josei").
        if _KANA_ONLY_RE.fullmatch(normalized):
            romaji = _katakana_to_romaji(_hiragana_to_katakana(normalized))
            tokens: list[str] = []
            normalized_token = _normalized_kana_query_token(self._tokenizer, self._mode, query)
            if normalized_token and normalized_token != normalized:
                tokens.append(normalized_token)
            if len(romaji) >= _MIN_TOKEN_LEN and romaji not in tokens:
                tokens.append(romaji)
            return tokens
        return self.tokenize(query)

    def find_term_spans(self, text: str, terms: Iterable[str]) -> list[tuple[int, int]]:
        normalized_terms = {term.lower() for term in terms if term}
        if not normalized_terms:
            return []
        tokenizer = self._tokenizer
        if tokenizer is None:
            return super().find_term_spans(text, normalized_terms)

        spans: list[tuple[int, int]] = []
        normalized_text = unicodedata.normalize("NFKC", text).lower()
        offset = 0
        for chunk in _split_for_sudachi(normalized_text):
            for morpheme in tokenizer.tokenize(chunk, self._mode):
                if not _should_index_morpheme(morpheme):
                    continue
                norm = morpheme.normalized_form().strip().lower()
                surface = morpheme.surface().strip().lower()
                reading_romaji = _compute_romaji(norm, surface, morpheme.reading_form().strip())
                if not ({norm, surface, reading_romaji} & normalized_terms):
                    continue
                begin = getattr(morpheme, "begin", lambda: None)()
                end = getattr(morpheme, "end", lambda: None)()
                if begin is None or end is None:
                    continue
                spans.append((offset + begin, offset + end))
            offset += len(chunk)
        return spans

    def build_search_tokens_from_tokens(self, title_tokens: list[str], body_tokens: list[str]) -> str:
        title_kanji_aliases = _kanji_aliases(title_tokens)
        body_kanji_aliases = _kanji_aliases(body_tokens)
        kanji_title = [token for token in title_tokens if not token.isascii()]
        romaji_title = [token for token in title_tokens if token.isascii()]
        kanji_body = [token for token in body_tokens if not token.isascii()]
        romaji_body = [token for token in body_tokens if token.isascii()]
        weighted = (
            kanji_title * 15 +
            title_kanji_aliases * 2 +
            romaji_title * 3 +
            kanji_body * 5 +
            body_kanji_aliases +
            romaji_body
        )
        return " ".join(weighted)

    def build_search_tokens(self, title: str, body: str) -> str:
        return self.build_search_tokens_from_tokens(self.tokenize(title), self.tokenize(body))
