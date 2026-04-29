import pytest

pytest.importorskip("duckdb")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
