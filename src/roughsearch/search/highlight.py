from __future__ import annotations

from roughsearch.analyzers.base import Analyzer


def make_snippet(body: str, terms: list[str], analyzer: Analyzer, size: int = 180) -> str:
    if not body:
        return ""
    spans = analyzer.find_term_spans(body, terms)
    start = 0
    if spans:
        first_start, first_end = spans[0]
        start = max(first_start - min(40, size // 2), 0)
        if start + size < first_end:
            start = max(first_end - size, 0)
    snippet = body[start : start + size]
    if start > 0:
        snippet = "..." + snippet
    if start + size < len(body):
        snippet = snippet + "..."
    return analyzer.highlight_terms(snippet, terms)
