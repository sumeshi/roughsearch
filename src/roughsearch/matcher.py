"""Single-string matching without constructing an index."""

from collections.abc import Callable, Iterable, Iterator, Mapping
from heapq import nlargest
from operator import itemgetter
from typing import TypeVar, Unpack

from roughsearch._native import NativeMatcher, NativeQuery
from roughsearch.analysis import Analyzer, AnalyzerOptions, Dictionary, PathArg
from roughsearch.index import Match, SearchMode

_T = TypeVar("_T")


def _keyed(
    items: Iterable[_T], key: Callable[[_T], str] | None
) -> Iterator[tuple[_T, str]]:
    if isinstance(items, (str, bytes, Mapping)):
        raise TypeError("items must be an iterable of records or strings")
    for item in items:
        text = item if key is None else key(item)
        if not isinstance(text, str):
            raise TypeError("items must be strings or key must return a string")
        yield item, text


class MatcherOptions(AnalyzerOptions, total=False):
    mode: SearchMode
    fuzzy: bool
    variants: bool


class Matcher:
    """Reusable query. Scores use match tiers and proximity without corpus statistics."""

    def __init__(
        self,
        query: str,
        *,
        mode: SearchMode = "prefix",
        fuzzy: bool = False,
        variants: bool = True,
        dictionary: Dictionary = "auto",
        user_dict: PathArg | None = None,
    ) -> None:
        analyzer = Analyzer(dictionary=dictionary, user_dict=user_dict)
        request = NativeQuery(query, mode, fuzzy, ([], []), {}, None)
        self._native = NativeMatcher(analyzer._native, request, variants)

    def match(self, text: str) -> bool:
        return self.score(text) > 0

    def score(self, text: str) -> float:
        return self._native.score(text)

    def rank(
        self,
        items: Iterable[_T],
        *,
        key: Callable[[_T], str] | None = None,
        limit: int | None = None,
    ) -> list[_T]:
        """Return matching items by descending score, preserving ties in input order."""
        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative")
        scored = (
            (score, item)
            for item, text in _keyed(items, key)
            if (score := self.score(text)) > 0
        )
        # Compare only scores. Records need not be orderable, even on ties.
        best = (
            sorted(scored, key=itemgetter(0), reverse=True)
            if limit is None
            else nlargest(limit, scored, key=itemgetter(0))
        )
        return [item for _, item in best]

    def matches(self, text: str) -> tuple[Match, ...]:
        return tuple(Match(*m) for m in self._native.matches(text))

    def highlight(self, text: str) -> str:
        return self._native.highlight(text)


def compile(query: str, **options: Unpack[MatcherOptions]) -> Matcher:
    """Compile once and reuse with any number of strings."""
    return Matcher(query, **options)


def match(query: str, text: str, **options: Unpack[MatcherOptions]) -> bool:
    return Matcher(query, **options).match(text)


def rank(
    query: str,
    items: Iterable[_T],
    *,
    key: Callable[[_T], str] | None = None,
    limit: int | None = None,
    **options: Unpack[MatcherOptions],
) -> list[_T]:
    """Score one pass over an iterable without constructing an index."""
    return Matcher(query, **options).rank(items, key=key, limit=limit)


def score(query: str, text: str, **options: Unpack[MatcherOptions]) -> float:
    return Matcher(query, **options).score(text)


def highlight(query: str, text: str, **options: Unpack[MatcherOptions]) -> str:
    """Return the entire escaped string with matches enclosed in <mark>."""
    return Matcher(query, **options).highlight(text)
