from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("roughsearch")
except PackageNotFoundError:  # pragma: no cover - editable/dev checkout
    __version__ = "0.1.0"

from roughsearch.core import Client, RoughSearch
try:
    from roughsearch.client import HttpClient, RoughSearchClient
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    HttpClient = None  # type: ignore[assignment]
    RoughSearchClient = None  # type: ignore[assignment]

__all__ = [
    "Client",
    "HttpClient",
    "RoughSearch",
    "RoughSearchClient",
    "__version__",
]
