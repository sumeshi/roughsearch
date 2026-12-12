"""Find candidate pairs in a collection without merging the original records."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar, Unpack

from roughsearch.analysis import Analyzer, AnalyzerOptions
from roughsearch.matcher import _keyed
from roughsearch.text import _KANJI, _cosine, _counts, _katakana, normalize

_T = TypeVar("_T")
Reason = Literal["exact", "normalized", "company", "reading", "tokens"]
_COMPANY = r"株式会社|有限会社|合同会社|[（(][株有同][）)]|[㈱㈲㍿]"
_AFFIX = re.compile(rf"^(?:{_COMPANY})\s*|\s*(?:{_COMPANY})$")


@dataclass(frozen=True, slots=True)
class Duplicate(Generic[_T]):
    """One candidate pair, with the original items and zero-based positions."""

    left: _T
    right: _T
    left_index: int
    right_index: int
    score: float
    reason: Reason


@dataclass(slots=True)
class _Features:
    raw: str
    normalized: str
    name: str
    reading: str
    counts: Counter[str]


def _compare(a: _Features, b: _Features) -> tuple[float, Reason]:
    if a.raw == b.raw:
        return 1.0, "exact"
    if a.normalized == b.normalized:
        return 1.0, "normalized"
    if a.name == b.name:
        return 1.0, "company"
    if a.reading and a.reading == b.reading:
        # A kana spelling can fill in missing kanji (山田商店 / ヤマダ商店).
        # Do not equate conflicting kanji just because they sound alike.
        left, right = set(_KANJI.findall(a.name)), set(_KANJI.findall(b.name))
        if left <= right or right <= left:
            return 1.0, "reading"
    return _cosine(a.counts, b.counts), "tokens"


def duplicates(
    items: Iterable[_T],
    *,
    key: Callable[[_T], str] | None = None,
    threshold: float = 0.85,
    company_names: bool = True,
    readings: bool = True,
    **options: Unpack[AnalyzerOptions],
) -> list[Duplicate[_T]]:
    """Find candidate pairs by spelling, company affixes, reading or token cosine."""
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    analyzer = Analyzer(**options)
    records: list[tuple[_T, _Features]] = []
    names: dict[str, list[int]] = defaultdict(list)
    sounds: dict[str, list[int]] = defaultdict(list)
    postings: dict[str, list[int]] = defaultdict(list)
    found: list[Duplicate[_T]] = []
    for i, (item, raw) in enumerate(_keyed(items, key)):
        # Match user dictionary surfaces before NFKC and case folding.
        surface = raw.strip()
        normalized = normalize(surface)
        if company_names:
            surface = _AFFIX.sub("", surface) or surface
        name = normalize(surface)
        tokens = analyzer.analyze(surface)
        reading = normalize(_katakana(surface, tokens)) if readings else ""
        counts = _counts(tokens)
        features = _Features(raw, normalized, name, reading, counts)
        records.append((item, features))
        if not name:
            continue

        candidates = set(names[name])
        names[name].append(i)
        if reading:
            candidates.update(sounds[reading])
            sounds[reading].append(i)

        # Probe rare terms first. Without a shared term in this prefix the
        # remaining vector alone bounds the cosine below the threshold.
        remaining = sum(n * n for n in counts.values())
        cutoff = remaining * threshold**2
        for word in sorted(counts, key=lambda w: len(postings[w])):
            candidates.update(postings[word])
            remaining -= counts[word] ** 2
            if remaining < cutoff and not math.isclose(remaining, cutoff):
                break
        for word in counts:
            postings[word].append(i)

        for j in candidates:
            previous, other = records[j]
            score, reason = _compare(other, features)
            if score >= threshold:
                found.append(Duplicate(previous, item, j, i, score, reason))

    found.sort(key=lambda pair: (-pair.score, pair.left_index, pair.right_index))
    return found
