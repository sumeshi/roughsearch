"""Dictionary extraction and non-recursive replacement at token boundaries."""

from collections.abc import Mapping, Sequence
from typing import Unpack

from roughsearch._native import NativeExtractor
from roughsearch.analysis import Analyzer, AnalyzerOptions
from roughsearch.index import Match

Entities = Mapping[str, Sequence[str]]


def _validate(text: str) -> None:
    if not isinstance(text, str):
        raise TypeError("entity names and aliases must be strings")
    if not text or text.strip() != text:
        raise ValueError("entity names and aliases must be non-empty and trimmed")


class Extractor:
    """Compile canonical names and aliases once for use across multiple texts."""

    def __init__(
        self,
        entities: Entities,
        *,
        variants: bool = True,
        readings: bool = False,
        **options: Unpack[AnalyzerOptions],
    ) -> None:
        if not isinstance(entities, Mapping):
            raise TypeError("entities must map canonical names to aliases")
        entries = []
        for name, aliases in entities.items():
            _validate(name)
            entries.append((name, name))
            if isinstance(aliases, str):
                aliases = [aliases]
            if not isinstance(aliases, Sequence):
                raise TypeError("aliases must be a string or a sequence of strings")
            for alias in aliases:
                _validate(alias)
                entries.append((alias, name))
        self._native = NativeExtractor(
            Analyzer(**options)._native, entries, variants, readings
        )

    def matches(self, text: str) -> tuple[Match, ...]:
        """Return every non-overlapping occurrence, with the canonical name in term."""
        return tuple(Match(*m) for m in self._native.matches(text))

    def extract(self, text: str) -> list[str]:
        """Return distinct canonical names in order of first mention."""
        return list(dict.fromkeys(m.term for m in self.matches(text)))


def extract(
    text: str,
    entities: Entities,
    *,
    variants: bool = True,
    readings: bool = False,
    **options: Unpack[AnalyzerOptions],
) -> list[str]:
    """Extract names using a mapping from canonical names to aliases."""
    return Extractor(entities, variants=variants, readings=readings, **options).extract(
        text
    )


def replace(
    text: str,
    replacements: Mapping[str, str],
    *,
    variants: bool = False,
    **options: Unpack[AnalyzerOptions],
) -> str:
    """Replace whole token sequences once, leaving all intervening text intact."""
    if not isinstance(replacements, Mapping) or not all(
        isinstance(value, str) for value in replacements.values()
    ):
        raise TypeError("replacements must map strings to strings")
    keys = Extractor(dict.fromkeys(replacements, ()), variants=variants, **options)
    parts: list[str] = []
    cursor = 0
    for match in keys.matches(text):
        parts.extend((text[cursor : match.start], replacements[match.term]))
        cursor = match.end
    parts.append(text[cursor:])
    return "".join(parts)
