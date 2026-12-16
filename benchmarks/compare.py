"""Compare the two public APIs on a small synthetic corpus with disk persistence."""

from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from roughsearch import Client, Index


def elapsed_ms(operation):
    start = perf_counter()
    operation()
    return 1000 * (perf_counter() - start)


def latency_ms(search, query):
    assert len(search(query)) == 10
    return median(elapsed_ms(lambda: search(query)) for _ in range(30))


def measure(name, populate, search, update):
    load = elapsed_ms(populate)
    latency = latency_ms(search, "認証")
    change = elapsed_ms(update)
    assert [hit.id for hit in search("revised")] == ["0"]
    print(
        f"{name}: batch {load:.1f} ms, search {latency:.2f} ms, update {change:.2f} ms"
    )


def compare(root, count):
    topics = [
        "認証",
        "登録",
        "検索",
        "更新",
        "削除",
        "接続",
        "設定",
        "管理",
        "検証",
        "集計",
    ]
    rows = [
        (
            str(i),
            f"API ガイド {i}",
            f"Python から {topics[i % len(topics)]} を行う方法を解説します。",
        )
        for i in range(count)
    ]
    documents = [{"id": key, "title": title, "body": body} for key, title, body in rows]
    print(f"{count} documents, top 10 with snippets, median of 30 warm searches")
    with Client(str(root / "docs.duckdb"), language="ja", create=True) as client:
        measure(
            "Client",
            lambda: client.add_documents(documents, reindex=True),
            lambda term: client.search(term, limit=10).hits,
            lambda: client.add("0", "API ガイド 0", "revised", reindex=True),
        )
    with Index(root / "index") as index:
        measure(
            "Index",
            lambda: index.upsert_many(rows),
            lambda term: index.search(term, limit=10),
            lambda: index.add("0", "revised", title="API ガイド 0"),
        )
        for query in ("認", "にんし", "nin", "python にん", "yth"):
            latency = latency_ms(lambda term: index.search(term, limit=10), query)
            print(f"Index {query!r}: {latency:.2f} ms")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        compare(Path(directory), 10_000)
