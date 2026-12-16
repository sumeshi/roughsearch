"""Source-preserving text segmentation. Offsets count Python characters."""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Literal

Split = Literal["markdown", "paragraph", "sentence", "line"]
_BOUNDARIES = {
    "markdown": re.compile(r"\n[ \t]*\n+"),
    "paragraph": re.compile(r"\n[ \t]*\n+"),
    "sentence": re.compile(r"""[。！？!?]+[」』”"]*|[.]+(?=\s|$)|\n+"""),
    "line": re.compile(r"\n"),
}
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _sections(text: str) -> list[tuple[int, str]]:
    """Ignore ATX-like lines inside fenced code blocks."""
    headings = [(0, "")]
    fence = ""
    pos = 0
    for line in text.splitlines(keepends=True):
        marker = _FENCE.match(line)
        if marker:
            run = marker[1]
            if not fence:
                fence = run
            elif run.startswith(fence) and not marker[2].strip():
                fence = ""
        elif not fence and (heading := _HEADING.match(line)):
            headings.append((pos, heading[1].strip()))
        pos += len(line)
    return headings


@dataclass(frozen=True, slots=True)
class Chunk:
    content: str
    start: int
    end: int
    line_start: int
    line_end: int
    heading: str


def chunks(
    text: str, *, split: Split = "paragraph", max_chars: int = 1200, overlap: int = 0
) -> list[Chunk]:
    """Pack paragraphs/sections up to max_chars, or keep lines/sentences separate."""
    if split not in _BOUNDARIES:
        raise ValueError("unknown split mode")
    if (
        type(max_chars) is not int
        or type(overlap) is not int
        or not 0 <= overlap < max_chars
    ):
        raise ValueError("expected 0 <= overlap < max_chars")
    newlines = [i for i, c in enumerate(text) if c == "\n"]
    headings = _sections(text) if split == "markdown" else [(0, "")]
    bounds = [m.end() for m in _BOUNDARIES[split].finditer(text)]
    out = []
    for i, (start, heading) in enumerate(headings):
        stop = headings[i + 1][0] if i + 1 < len(headings) else len(text)
        previous = start
        while start < stop:
            cap = min(stop, start + max_chars)
            lo = bisect_right(bounds, previous)
            hi = bisect_right(bounds, cap)
            if lo < hi and split in ("line", "sentence"):
                end = bounds[lo]
            elif cap < stop and lo < hi:
                end = bounds[hi - 1]
            else:
                end = cap
            if text[previous:end].strip():
                out.append(
                    Chunk(
                        text[start:end],
                        start,
                        end,
                        bisect_right(newlines, start - 1) + 1,
                        bisect_right(newlines, end - 2) + 1,
                        heading,
                    )
                )
            if end == stop:
                break
            previous = end
            start = max(start + 1, end - overlap)
    return out
