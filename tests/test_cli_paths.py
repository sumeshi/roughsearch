import pytest

pytest.importorskip("duckdb")

from roughsearch import Client


def test_client_raises_for_uninitialized_database(tmp_path):
    with pytest.raises(FileNotFoundError, match="database not initialized"):
        Client(str(tmp_path / "missing.duckdb"), language="en")


def test_add_path_raises_for_missing_directory(tmp_path):
    with (
        Client(str(tmp_path / "docs.duckdb"), language="en", create=True) as rs,
        pytest.raises(FileNotFoundError, match="path not found"),
    ):
        rs.add_path(str(tmp_path / "missing"))


def test_add_path_raises_for_file_path(tmp_path):
    file_path = tmp_path / "one.txt"
    file_path.write_text("hello", encoding="utf-8")
    with (
        Client(str(tmp_path / "docs.duckdb"), language="en", create=True) as rs,
        pytest.raises(NotADirectoryError, match="path is not a directory"),
    ):
        rs.add_path(str(file_path))
