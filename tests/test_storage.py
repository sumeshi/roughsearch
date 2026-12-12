import subprocess
import sys

import pytest

from roughsearch import Index


def test_stream_consumes_only_one_batch_and_last_value_wins():
    with Index() as index:

        def stream():
            yield 1, "old"
            yield 2, "other"
            assert index.count("old") == 1
            yield 1, "new"
            yield 3, "third"
            assert index.count("old") == 0
            yield 4, "last"

        index.upsert_many(stream(), batch_size=2)
        assert index.search_ids("new") == [1]
        assert index.search_ids("last") == [4]


def test_failure_leaves_only_completed_batches():
    with Index() as index:
        with pytest.raises(ValueError, match="too long"):
            index.upsert_many(
                [(1, "first"), (2, "first"), (3, "partial"), ("x" * 70000, "bad")],
                batch_size=2,
            )
        assert index.count("first") == 2
        assert index.count("partial") == 0
        with pytest.raises(ValueError, match="too long"):
            index.upsert_many([(1, "partial"), ("x" * 70000, "bad")], batch_size=None)
        assert index.count("first") == 2
        for invalid in (0, -1, True):
            with pytest.raises(ValueError, match="batch_size"):
                index.upsert_many([], batch_size=invalid)


def test_read_only_requires_existing_index(tmp_path):
    with pytest.raises(ValueError, match="path"):
        Index(read_only=True)
    with pytest.raises(FileNotFoundError):
        Index(tmp_path / "missing", read_only=True)
    assert not (tmp_path / "missing").exists()


def test_readers_observe_committed_changes_only_after_reload(tmp_path):
    with Index(tmp_path) as writer:
        writer.add(1, "old")
        with Index(tmp_path, read_only=True) as a, Index(tmp_path, read_only=True) as b:
            assert a.search_ids("old") == [1]
            with pytest.raises(ValueError, match="read-only"):
                a.upsert_many([])
            with pytest.raises(ValueError, match="read-only"):
                a.delete(1)
            with pytest.raises(ValueError, match="read-only"):
                a.add(1, "bad")
            writer.add(1, "new")
            assert not b.count("new")
            a.reload()
            assert a.search_ids("new") == [1]
            assert a.suggest("ol") == []
            assert b.search_ids("old") == [1]
            b.reload()
            assert b.suggest("ne") == ["new"]


def test_separate_python_process_can_read_while_writer_is_open(tmp_path):
    with Index(tmp_path) as writer:
        writer.add(1, "認証")
        subprocess.run(
            [
                sys.executable,
                "-c",
                """import sys
from roughsearch import Index
with Index(sys.argv[1], read_only=True) as index:
    assert index.search_ids("nin") == [1]
    assert index.suggest("にんしょ") == ["認証"]
""",
                str(tmp_path),
            ],
            check=True,
            timeout=30,
        )
        writer.add(2, "認証手順")
        assert writer.count("認証") == 2


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX directory permissions")
def test_read_only_needs_no_write_permission(tmp_path):
    with Index(tmp_path) as index:
        index.add(1, "認証")
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in tmp_path.iterdir()}
    try:
        for path in before:
            path.chmod(0o400)
        tmp_path.chmod(0o500)
        with Index(tmp_path, read_only=True) as reader:
            reader.reload()
            assert reader.search_ids("にんしょ") == [1]
        assert before == {
            p: (p.stat().st_mtime_ns, p.stat().st_size) for p in tmp_path.iterdir()
        }
    finally:
        tmp_path.chmod(0o700)
        for path in before:
            path.chmod(0o600)
