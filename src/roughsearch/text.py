"""Small text transformations using the same dictionaries as Index."""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from html import escape
from typing import Unpack

from roughsearch.analysis import AnalyzerOptions, SplitMode, Token, analyze

_HIRAGANA = str.maketrans({n: n - 0x60 for n in range(0x30A1, 0x30F7)})
_KANJI = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f々]")
_SENTENCE = re.compile(r"""(?:[。！？!?]+|\.+(?=[\s"')”’]|$))["'」』】）)”’]*|\r?\n+""")
_CONTENT = {"名詞", "形容詞", "形状詞", "副詞", "動詞"}


def normalize(text: str) -> str:
    """Apply Unicode NFKC and lowercase as in the search analyzer."""
    return unicodedata.normalize("NFKC", text).lower()


def katakana(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> str:
    """Read Japanese in katakana while preserving punctuation and identifiers."""
    return _katakana(text, analyze(text, mode=mode, **options))


def _katakana(text: str, tokens: Iterable[Token]) -> str:
    parts: list[str] = []
    cursor = 0
    for t in tokens:
        parts.append(text[cursor : t.start])
        parts.append(t.surface if t.pos in {"補助記号", "記号"} else t.reading)
        cursor = t.end
    return "".join(parts) + text[cursor:]


def hiragana(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> str:
    return katakana(text, mode=mode, **options).translate(_HIRAGANA)


def lemmas(
    text: str, *, mode: SplitMode = "A", **options: Unpack[AnalyzerOptions]
) -> list[str]:
    """Return dictionary forms of content words in input order."""
    return [t.lemma for t in analyze(text, mode=mode, **options) if t.pos in _CONTENT]


def sentences(text: str) -> list[str]:
    """Split on Japanese and English sentence ends or newlines, retaining punctuation."""
    chunks = []
    start = 0
    for boundary in _SENTENCE.finditer(text):
        if chunk := text[start : boundary.end()].strip():
            chunks.append(chunk)
        start = boundary.end()
    if tail := text[start:].strip():
        chunks.append(tail)
    return chunks


def _ruby(token: Token) -> str:
    word = token.surface
    kana = token.reading.translate(_HIRAGANA)
    if not _KANJI.search(word) or not kana or _KANJI.search(kana):
        return escape(word)
    # Keep shared kana outside the ruby span, as in 食(た)べ and 住(す)ん.
    start = 0
    while start < min(len(word), len(kana)) and word[start] == kana[start]:
        start += 1
    end = len(word)
    while end > start and len(kana) > start + 1 and word[end - 1] == kana[-1]:
        end -= 1
        kana = kana[:-1]
    return (
        escape(word[:start])
        + "<ruby>"
        + escape(word[start:end])
        + "<rt>"
        + escape(kana[start:])
        + "</rt></ruby>"
        + escape(word[end:])
    )


def furigana(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> str:
    """Render escaped HTML with hiragana ruby annotations on kanji."""
    parts: list[str] = []
    cursor = 0
    for t in analyze(text, mode=mode, **options):
        parts.extend((escape(text[cursor : t.start]), _ruby(t)))
        cursor = t.end
    return "".join(parts) + escape(text[cursor:])


def _counts(tokens: Iterable[Token]) -> Counter[str]:
    return Counter(normalize(t.normalized) for t in tokens if t.pos in _CONTENT)


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(n * b[w] for w, n in a.items())
    norm = math.sqrt(sum(n * n for n in a.values()) * sum(n * n for n in b.values()))
    return dot / norm


def similarity(left: str, right: str, **options: Unpack[AnalyzerOptions]) -> float:
    """Cosine similarity of normalized content-word counts, independent of order."""
    return _cosine(
        _counts(analyze(left, **options)), _counts(analyze(right, **options))
    )
