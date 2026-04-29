from __future__ import annotations


def make_snippet(body: str, terms: list[str], size: int = 180) -> str:
    if not body:
        return ""
    lower_body = body.lower()
    positions = [lower_body.find(term.lower()) for term in terms if term]
    positions = [pos for pos in positions if pos >= 0]
    start = max(min(positions) - 40, 0) if positions else 0
    snippet = body[start : start + size]
    if start > 0:
        snippet = "..." + snippet
    if start + size < len(body):
        snippet = snippet + "..."
    for term in sorted({term for term in terms if term}, key=len, reverse=True):
        snippet = snippet.replace(term, f"<mark>{term}</mark>")
        snippet = snippet.replace(term.lower(), f"<mark>{term.lower()}</mark>")
    return snippet
