from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

from roughsearch.index import Hit, Index

if TYPE_CHECKING:
    from roughsearch.client import HttpClient, RoughSearchClient
    from roughsearch.core import Client, RoughSearch

try:
    __version__ = version("roughsearch")
except PackageNotFoundError:  # pragma: no cover - editable/dev checkout
    __version__ = "0.1.0"


def __getattr__(name: str):
    # Index users need neither the DuckDB engine nor the HTTP client at import time.
    if name in {"Client", "RoughSearch"}:
        from roughsearch import core

        return getattr(core, name)
    if name in {"HttpClient", "RoughSearchClient"}:
        try:
            from roughsearch import client
        except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
            return None
        return getattr(client, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "Client",
    "HttpClient",
    "Hit",
    "Index",
    "RoughSearch",
    "RoughSearchClient",
    "__version__",
]
