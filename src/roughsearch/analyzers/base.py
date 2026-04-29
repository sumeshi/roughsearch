from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable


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

    def build_search_tokens(self, title: str, body: str) -> str:
        title_tokens = self.tokenize(title)
        body_tokens = self.tokenize(body)
        weighted = title_tokens * 3 + body_tokens
        return " ".join(weighted)

    def highlight_terms(self, text: str, terms: Iterable[str]) -> str:
        highlighted = text
        for term in sorted({t for t in terms if t}, key=len, reverse=True):
            highlighted = highlighted.replace(term, f"<mark>{term}</mark>")
        return highlighted
