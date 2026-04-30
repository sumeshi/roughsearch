from __future__ import annotations

from roughsearch.analyzers.base import Analyzer


def _find_literal_spans(body: str, terms: list[str]) -> list[tuple[int, int]]:
    lower_body = body.lower()
    spans: list[tuple[int, int]] = []
    for term in sorted({term.lower() for term in terms if term}, key=len, reverse=True):
        start = lower_body.find(term)
        if start >= 0:
            spans.append((start, start + len(term)))
    return spans


def _highlight_literal_terms(text: str, terms: list[str]) -> str:
    spans = _find_literal_spans(text, terms)
    if not spans:
        return text
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
            continue
        merged[-1] = (merged[-1][0], max(merged[-1][1], end))

    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        if cursor < start:
            parts.append(text[cursor:start])
        parts.append(f"<mark>{text[start:end]}</mark>")
        cursor = end
    if cursor < len(text):
        parts.append(text[cursor:])
    return "".join(parts)


def make_snippet(body: str, terms: list[str], analyzer: Analyzer, size: int = 180) -> str:
    if not body:
        return ""
    spans = _find_literal_spans(body, terms)
    used_literal_spans = bool(spans)
    body_for_snippet = body
    if not spans:
        body_for_snippet = body[: size * 5]
        spans = analyzer.find_term_spans(body_for_snippet, terms)
    start = 0
    if spans:
        first_start, first_end = spans[0]
        start = max(first_start - min(40, size // 2), 0)
        if start + size < first_end:
            start = max(first_end - size, 0)
    snippet = body_for_snippet[start : start + size]
    if start > 0:
        snippet = "..." + snippet
    if start + size < len(body_for_snippet):
        snippet = snippet + "..."
    if used_literal_spans:
        return _highlight_literal_terms(snippet, terms)
    return analyzer.highlight_terms(snippet, terms)
