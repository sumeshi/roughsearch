from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

from roughsearch.analysis import (
    Analyzer,
    Token,
    analyze,
    keywords,
    nouns,
    reading,
    romaji,
    tokenize,
)
from roughsearch.duplicates import Duplicate, duplicates
from roughsearch.entities import Extractor, extract, replace
from roughsearch.index import (
    Explanation,
    Hit,
    Index,
    IndexStats,
    Match,
    Page,
    SyncResult,
)
from roughsearch.matcher import Matcher, compile, highlight, match, rank, score
from roughsearch.passages import Chunk, chunks
from roughsearch.retrieval import Recency, fuse
from roughsearch.search import search
from roughsearch.text import (
    furigana,
    hiragana,
    katakana,
    lemmas,
    normalize,
    sentences,
    similarity,
)

if TYPE_CHECKING:
    from roughsearch.client import HttpClient as HttpClient
    from roughsearch.core import Client as Client

try:
    __version__ = version("roughsearch")
except PackageNotFoundError:  # pragma: no cover - editable/dev checkout
    __version__ = "0+unknown"


def __getattr__(name: str):
    # Import the optional clients only when requested.
    try:
        if name == "Client":
            from roughsearch.core import Client

            return Client
        if name == "HttpClient":
            from roughsearch.client import HttpClient

            return HttpClient
    except ModuleNotFoundError as exc:
        if exc.name not in {"duckdb", "httpx", "pydantic"}:
            raise
        raise ImportError(f"Install 'roughsearch[duckdb]' to use {name}") from exc
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "Chunk",
    "chunks",
    "Recency",
    "fuse",
    "Analyzer",
    "Token",
    "analyze",
    "tokenize",
    "nouns",
    "keywords",
    "reading",
    "romaji",
    "Explanation",
    "Match",
    "Hit",
    "Index",
    "Page",
    "IndexStats",
    "SyncResult",
    "search",
    "normalize",
    "hiragana",
    "katakana",
    "lemmas",
    "sentences",
    "furigana",
    "similarity",
    "Duplicate",
    "duplicates",
    "Extractor",
    "extract",
    "replace",
    "Matcher",
    "compile",
    "match",
    "score",
    "rank",
    "highlight",
    "__version__",
]
