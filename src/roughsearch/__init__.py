from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

from roughsearch.index import Hit, Index

if TYPE_CHECKING:
    from roughsearch.client import HttpClient as HttpClient
    from roughsearch.core import Client as Client

try:
    __version__ = version("roughsearch")
except PackageNotFoundError:  # pragma: no cover - editable/dev checkout
    __version__ = "0.1.0"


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


__all__ = ["Hit", "Index", "__version__"]
