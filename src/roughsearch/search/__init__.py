"""One-off searches over Python iterables."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal, TypeVar

from roughsearch.analysis import Dictionary, PathArg
from roughsearch.index import Index, SearchMode

_T = TypeVar("_T", bound=str | Mapping[str, object])


def search(
    query: str,
    documents: Iterable[_T],
    *,
    fields: Sequence[str] | None = None,
    limit: int = 20,
    offset: int = 0,
    mode: SearchMode | Literal["auto"] = "prefix",
    fuzzy: bool = False,
    variants: bool = True,
    dictionary: Dictionary = "auto",
    user_dict: PathArg | None = None,
) -> list[_T]:
    """Return the original strings or mappings, ranked by a temporary index."""
    if isinstance(documents, (str, bytes, Mapping)):
        raise TypeError("documents must be an iterable of strings or mappings")
    if fields is not None and (
        isinstance(fields, str)
        or not fields
        or not all(isinstance(k, str) for k in fields)
    ):
        raise ValueError("fields must be a non-empty sequence of field names")
    items: list[_T] = []

    def rows() -> Iterable[tuple[int, str, str]]:
        for i, item in enumerate(documents):
            items.append(item)
            if isinstance(item, str):
                if fields is not None:
                    raise TypeError("fields can only be used with mappings")
                yield i, "", item
            elif isinstance(item, Mapping):
                selected = fields if fields is not None else ("title", "body")
                values = {
                    k: item[k] for k in selected if k in item and item[k] is not None
                }
                if not all(isinstance(v, str) for v in values.values()):
                    raise TypeError("selected fields must contain strings or None")
                title = values.pop("title", "")
                yield i, str(title), "\n".join(map(str, values.values()))
            else:
                raise TypeError("documents must contain strings or mappings")

    with Index(dictionary=dictionary, user_dict=user_dict, variants=variants) as index:
        index.upsert_many(rows())
        ids = index.search_ids(query, limit, offset=offset, mode=mode, fuzzy=fuzzy)
        return [items[int(i)] for i in ids]
