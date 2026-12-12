"""Single-string matching without constructing an index."""

from typing import Unpack

from roughsearch._native import NativeMatcher, NativeQuery
from roughsearch.analysis import Analyzer, AnalyzerOptions, Dictionary, PathArg
from roughsearch.index import Match, SearchMode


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
        dictionary: Dictionary = "core",
        user_dict: PathArg | None = None,
    ) -> None:
        analyzer = Analyzer(dictionary=dictionary, user_dict=user_dict)
        request = NativeQuery(query, mode, fuzzy, ([], []), {}, None)
        self._native = NativeMatcher(analyzer._native, request, variants)

    def match(self, text: str) -> bool:
        return self.score(text) > 0

    def score(self, text: str) -> float:
        return self._native.score(text)

    def matches(self, text: str) -> tuple[Match, ...]:
        return tuple(Match(*m) for m in self._native.matches(text))

    def highlight(self, text: str) -> str:
        return self._native.highlight(text)


def compile(query: str, **options: Unpack[MatcherOptions]) -> Matcher:
    """Compile once and reuse with any number of strings."""
    return Matcher(query, **options)


def match(query: str, text: str, **options: Unpack[MatcherOptions]) -> bool:
    return Matcher(query, **options).match(text)


def score(query: str, text: str, **options: Unpack[MatcherOptions]) -> float:
    return Matcher(query, **options).score(text)


def highlight(query: str, text: str, **options: Unpack[MatcherOptions]) -> str:
    """Return the entire escaped string with matches enclosed in <mark>."""
    return Matcher(query, **options).highlight(text)
