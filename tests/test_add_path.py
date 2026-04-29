import pytest

pytest.importorskip("duckdb")

from roughsearch import Client


def test_add_path_without_glob_adds_all_text_files(tmp_path):
    docs = tmp_path / "docs"
    nested = docs / "nested"
    nested.mkdir(parents=True)
    (docs / "a.txt").write_text("alpha", encoding="utf-8")
    (nested / "b.md").write_text("beta", encoding="utf-8")

    with Client(str(tmp_path / "docs.duckdb"), language="en", create=True) as rs:
        count = rs.add_path(str(docs))

    assert count == 2


def test_add_path_supports_recursive_glob_pattern(tmp_path):
    docs = tmp_path / "docs"
    nested = docs / "nested"
    nested.mkdir(parents=True)
    (docs / "a.txt").write_text("alpha", encoding="utf-8")
    (nested / "b.txt").write_text("beta", encoding="utf-8")
    (nested / "c.md").write_text("gamma", encoding="utf-8")

    with Client(str(tmp_path / "docs.duckdb"), language="en", create=True) as rs:
        count = rs.add_path(str(docs), glob="**/*.txt")

    assert count == 2
