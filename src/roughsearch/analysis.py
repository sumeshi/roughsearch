"""Japanese morphology and mixed Japanese/English keyword extraction."""

from __future__ import annotations

import csv
import hashlib
import io
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import version
from importlib.resources import files
from importlib.util import find_spec
from os import PathLike
from pathlib import Path
from typing import Literal, TypedDict, Unpack

from roughsearch._native import NativeAnalyzer

Dictionary = Literal["auto", "small", "core", "full"]
SplitMode = Literal["A", "B", "C"]
PathArg = str | PathLike[str]


class AnalyzerOptions(TypedDict, total=False):
    dictionary: Dictionary
    user_dict: PathArg | None


@dataclass(frozen=True, slots=True)
class Token:
    """One original surface with offsets suitable for text[start:end]."""

    surface: str
    lemma: str
    normalized: str
    pos: str
    subpos: str
    reading: str
    romaji: str
    start: int
    end: int


def _entries(data: bytes) -> list[tuple[str, str, str]]:
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    entries: dict[str, tuple[str, str, str]] = {}
    for row in rows:
        if not row or not any(cell.strip() for cell in row):
            continue
        if len(row) not in (2, 3):
            raise ValueError(
                f"expected surface,reading[,normalized] on line {rows.line_num}"
            )
        surface, reading, *rest = (s.strip() for s in row)
        normalized = rest[0] if rest else surface
        reading = unicodedata.normalize("NFKC", reading)
        if (
            not surface
            or not normalized
            or not reading
            or any(c.isspace() or c == "\0" for c in surface + normalized)
            or not all(
                "ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヶ" or c == "ー" for c in reading
            )
        ):
            raise ValueError(f"invalid user dictionary entry on line {rows.line_num}")
        if surface in entries:
            raise ValueError(f"duplicate user dictionary surface {surface!r}")
        entries[surface] = (surface, reading, normalized)
    if not entries:
        raise ValueError("empty user dictionary")
    return list(entries.values())


def _resolve(dictionary: Dictionary) -> Dictionary:
    if dictionary == "auto":
        for name in ("core", "small", "full"):
            if find_spec(f"sudachidict_{name}") is not None:
                return name
        raise ImportError(
            "Install a Japanese dictionary with 'roughsearch[core]', "
            "'roughsearch[small]' or 'roughsearch[full]'"
        )
    if dictionary not in ("small", "core", "full"):
        raise ValueError("dictionary must be 'auto', 'small', 'core' or 'full'")
    return dictionary


def _load(dictionary: Dictionary, user_dict: PathArg | None) -> NativeAnalyzer:
    name = f"sudachidict_{dictionary}"
    try:
        system = files(name) / "resources" / "system.dic"
    except ModuleNotFoundError as error:
        raise ImportError(
            f"Install 'roughsearch[{dictionary}]' to use the {dictionary} dictionary"
        ) from error
    # Verify dictionary choice and user data on reopen, independently of the path.
    tag = f"roughsearch:6:{dictionary}:{version(name)}"
    entries = []
    compiled = None
    if user_dict is not None:
        path = Path(user_dict).resolve(strict=True)
        suffix = path.suffix.lower()
        if suffix == ".csv":
            data = path.read_bytes()
            entries = _entries(data)
            digest = hashlib.sha256(data)
        elif suffix == ".dic":
            compiled = path
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256")
        else:
            raise ValueError("user_dict must be a .csv or .dic file")
        tag += f":{suffix}:{digest.hexdigest()}"
    return NativeAnalyzer(
        str(files("sudachipy") / "resources"), str(system), tag, entries, compiled
    )


@lru_cache(maxsize=2)
def _default(dictionary: Dictionary) -> NativeAnalyzer:
    return _load(dictionary, None)


class Analyzer:
    """Reuse a dictionary without creating an index or acquiring a writer lock."""

    def __init__(
        self, *, dictionary: Dictionary = "auto", user_dict: PathArg | None = None
    ) -> None:
        dictionary = _resolve(dictionary)
        self._native = (
            _default(dictionary) if user_dict is None else _load(dictionary, user_dict)
        )

    def analyze(self, text: str, *, mode: SplitMode = "A") -> list[Token]:
        return [Token(*t) for t in self._native.analyze(text, mode)]

    def tokenize(self, text: str, *, mode: SplitMode = "A") -> list[str]:
        return [t.surface for t in self.analyze(text, mode=mode)]

    def nouns(self, text: str, *, mode: SplitMode = "C") -> list[str]:
        return [t.surface for t in self.analyze(text, mode=mode) if t.pos == "名詞"]

    def reading(self, text: str, *, mode: SplitMode = "C") -> str:
        return self._native.render(text, mode, False)

    def romaji(self, text: str, *, mode: SplitMode = "C") -> str:
        return self._native.render(text, mode, True)

    def keywords(self, text: str, limit: int = 10) -> list[str]:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        return self._native.keywords(text, limit)


def analyze(
    text: str, *, mode: SplitMode = "A", **options: Unpack[AnalyzerOptions]
) -> list[Token]:
    """Return morphology, normalized forms, readings and character offsets."""
    return Analyzer(**options).analyze(text, mode=mode)


def tokenize(
    text: str, *, mode: SplitMode = "A", **options: Unpack[AnalyzerOptions]
) -> list[str]:
    """Split into original surfaces, preserving technical names like C++."""
    return Analyzer(**options).tokenize(text, mode=mode)


def nouns(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> list[str]:
    """Return nouns, including identifiers, in input order."""
    return Analyzer(**options).nouns(text, mode=mode)


def reading(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> str:
    """Return katakana readings, preserving spaces and identifiers."""
    return Analyzer(**options).reading(text, mode=mode)


def romaji(
    text: str, *, mode: SplitMode = "C", **options: Unpack[AnalyzerOptions]
) -> str:
    """Romanize Japanese readings, preserving spaces and identifiers."""
    return Analyzer(**options).romaji(text, mode=mode)


def keywords(
    text: str, limit: int = 10, **options: Unpack[AnalyzerOptions]
) -> list[str]:
    """Return distinct content terms by frequency, then first appearance."""
    return Analyzer(**options).keywords(text, limit)
