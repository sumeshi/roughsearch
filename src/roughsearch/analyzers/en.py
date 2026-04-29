from __future__ import annotations

import re
import unicodedata

from roughsearch.analyzers.base import Analyzer

TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")


class EnglishAnalyzer(Analyzer):
    language = "en"

    def tokenize(self, text: str) -> list[str]:
        normalized = unicodedata.normalize("NFKC", text).lower()
        return [token for token in TOKEN_RE.findall(normalized) if token]
