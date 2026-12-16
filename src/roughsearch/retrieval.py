"""Ranking utilities for search results and external ID rankings."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from .index import Hit

Id = TypeVar("Id", str, int)


def fuse(
    *rankings: Iterable[Id],
    method: str = "rrf",
    k: int = 60,
    weights: Sequence[float] | None = None,
) -> list[Id]:
    """Weighted reciprocal rank fusion of ordered IDs. Break ties by first appearance."""
    if method != "rrf" or type(k) is not int or k < 0:
        raise ValueError("expected method='rrf' and k >= 0")
    if weights is None:
        weights = [1.0] * len(rankings)
    if len(weights) != len(rankings) or any(
        not math.isfinite(w) or w < 0 for w in weights
    ):
        raise ValueError("expected one finite nonnegative weight per ranking")
    scores: dict[Id, float] = defaultdict(float)
    for weight, ranking in zip(weights, rankings):
        if weight:
            for position, key in enumerate(dict.fromkeys(ranking), 1):
                scores[key] += weight / (k + position)
    return sorted(scores, key=scores.__getitem__, reverse=True)


@dataclass(frozen=True)
class Recency:
    """At half_life the time bonus is halved. Naive ISO timestamps use UTC."""

    field: str
    half_life: timedelta
    now: datetime | None = None
    weight: float = 1.0

    def __post_init__(self):
        if (
            self.half_life.total_seconds() <= 0
            or not math.isfinite(self.weight)
            or self.weight < 0
        ):
            raise ValueError(
                "expected positive half_life and nonnegative finite weight"
            )

    def bonus(self, hit: Hit, now: datetime) -> float:
        value = hit.metadata.get(self.field)
        if value is None:
            return 0.0
        if isinstance(value, str):
            stamp = datetime.fromisoformat(value)
        elif type(value) in (float, int):
            stamp = datetime.fromtimestamp(value, timezone.utc)
        else:
            raise ValueError("expected ISO date or Unix seconds")
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = max(timedelta(), now - stamp)
        return self.weight * 2 ** (-(age / self.half_life))


def _window_start(hit: Hit, budget: int) -> int:
    """Center the shortest span covering the most distinct query terms."""
    spans = sorted((m for m in hit.matches if m.field == "body"), key=lambda m: m.start)
    if not spans:
        return 0
    best = (0, 0)
    center = (spans[0].start + spans[0].end) // 2
    counts: Counter[str] = Counter()
    left = 0
    for right, match in enumerate(spans):
        counts[match.term] += 1
        while left <= right:
            first = spans[left]
            width = match.end - first.start
            if width <= budget and counts[first.term] == 1:
                quality = (len(counts), -width)
                if quality > best:
                    best = quality
                    center = (first.start + match.end) // 2
                break
            counts[first.term] -= 1
            if not counts[first.term]:
                del counts[first.term]
            left += 1
    return min(max(0, center - budget // 2), len(hit.content) - budget)


def select(
    hits: list[Hit],
    *,
    limit: int,
    offset: int,
    max_chars: int | None,
    diversify: bool,
    recency: Recency | None,
    importance: str | None,
) -> list[Hit]:
    if recency or importance:
        now = (recency.now if recency else None) or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        def boost(hit: Hit) -> Hit:
            factor = 1.0
            if recency:
                factor += recency.bonus(hit, now)
            if importance:
                value = hit.metadata.get(importance, 0)
                if (
                    not isinstance(value, (float, int))
                    or isinstance(value, bool)
                    or not 0 <= value <= 1
                ):
                    raise ValueError("importance must be between 0 and 1")
                factor += value
            return replace(hit, score=hit.score * factor)

        hits = sorted(map(boost, hits), key=lambda h: h.score, reverse=True)
    if diversify:
        unique = []
        deferred = []
        sources = set()
        seen = set()
        # Compare normalized character shingles only within the bounded pool.
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        lengths: list[int] = []
        for hit in hits:
            key = "".join((hit.content or hit.title).casefold().split())
            if key in seen:
                continue
            if len(key) >= 40:
                # Count occurrences too: repeated text may have very few
                # distinct shingles. Accumulate overlap only for shared grams.
                size = len(key) - 4
                grams = Counter(key[i : i + 5] for i in range(size))
                common: Counter[int] = Counter()
                for gram, count in grams.items():
                    for pos, other_count in postings[gram]:
                        common[pos] += min(count, other_count)
                if any(
                    shared >= 0.9 * max(size, lengths[pos])
                    for pos, shared in common.items()
                ):
                    continue
                for gram, count in grams.items():
                    postings[gram].append((len(lengths), count))
                lengths.append(size)
            seen.add(key)
            path = hit.path
            if path and path in sources:
                deferred.append(hit)
            else:
                unique.append(hit)
            sources.add(path)
        hits = unique + deferred
    results = []
    for hit in hits[offset : offset + limit]:
        if max_chars is not None:
            if max_chars == 0:
                break
            if len(hit.content) > max_chars:
                start = _window_start(hit, max_chars)
                removed = hit.content[:start].count("\n")
                hit = replace(
                    hit,
                    content=hit.content[start : start + max_chars],
                    content_offset=start,
                    lines_skipped=removed,
                )
            max_chars -= len(hit.content)
        results.append(hit)
    return results
