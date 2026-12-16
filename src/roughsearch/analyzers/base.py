from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(slots=True)
class AnalyzedText:
    tokens: list[str]

    @property
    def joined(self) -> str:
        return " ".join(self.tokens)


class Analyzer(ABC):
    language: str

    @abstractmethod
    def tokenize(self, text: str) -> list[str]:
        raise NotImplementedError

    def analyze(self, text: str) -> AnalyzedText:
        return AnalyzedText(tokens=self.tokenize(text))

    def normalize_query(self, query: str) -> list[str]:
        return self.tokenize(query)

    def build_search_tokens_from_tokens(self, title_tokens: list[str], body_tokens: list[str]) -> str:
        weighted = title_tokens * 3 + body_tokens
        return " ".join(weighted)

    def build_search_tokens(self, title: str, body: str) -> str:
        return self.build_search_tokens_from_tokens(self.tokenize(title), self.tokenize(body))

    def find_term_spans(self, text: str, terms: Iterable[str]) -> list[tuple[int, int]]:
        normalized_terms = {term.lower() for term in terms if term}
        if not normalized_terms:
            return []
        spans: list[tuple[int, int]] = []
        for term in sorted(normalized_terms, key=len, reverse=True):
            for match in re.finditer(re.escape(term), text.lower()):
                spans.append(match.span())
        return spans

    def highlight_terms(self, text: str, terms: Iterable[str]) -> str:
        spans = self.find_term_spans(text, terms)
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
