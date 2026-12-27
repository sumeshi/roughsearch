"""Measure repeated commits and a full ID scan on a temporary disk index."""

import json
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from roughsearch import Index


def measure(operation, rounds):
    times = []
    for i in range(rounds):
        start = perf_counter()
        operation(i)
        times.append(1000 * (perf_counter() - start))
    return round(median(times), 3)


def rows(batch):
    return [
        (i, "データベースの接続がタイムアウトしました。再接続を試みます。")
        for i in range(batch * 1000, (batch + 1) * 1000)
    ]


def benchmark(index):
    def rotate(i):
        index.sync(rows(20 + i), deleted_ids=range(i * 1000, (i + 1) * 1000))

    def remove(i):
        index.delete_many(range(8000 + i * 1000, 9000 + i * 1000))

    def scan(_):
        count = sum(1 for _ in index.scan_ids("接続"))
        assert count == 12000

    results = {
        "upsert_1000_ms": measure(lambda i: index.upsert_many(rows(i)), 20),
        "sync_1000_in_1000_out_ms": measure(rotate, 8),
        "delete_1000_ms": measure(remove, 8),
        "scan_12000_ids_ms": measure(scan, 10),
    }
    assert set(index.scan_ids("接続")) == set(range(16000, 28000))
    return results


if __name__ == "__main__":
    with TemporaryDirectory() as path, Index(path) as index:
        print(json.dumps(benchmark(index), indent=2))
