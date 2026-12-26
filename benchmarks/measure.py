"""Measure one persistent Index, including native memory and index size."""

import argparse
import json
import platform
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter

import psutil

from roughsearch import Index


def documents(count):
    topics = (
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
    )
    for i in range(count):
        yield (
            i,
            f"API ガイド {i}",
            f"Python から {topics[i % 10]} を行う方法を解説します。",
            {"project": i % 3},
        )


def load_documents(filename, count):
    if not filename:
        yield from documents(count)
        return
    with open(filename, encoding="utf-8") as stream:
        for i, line in enumerate(stream):
            if line.strip():
                row = json.loads(line)
                yield (
                    row.get("id", i),
                    row.get("title", ""),
                    row["body"],
                    row.get("metadata", {}),
                )


def latency(operation, repetitions):
    returned = len(operation())
    times = []
    for _ in range(repetitions):
        start = perf_counter()
        operation()
        times.append(1000 * (perf_counter() - start))
    return {
        "returned": returned,
        "median_ms": round(median(times), 3),
        "p95_ms": round(sorted(times)[ceil(0.95 * repetitions) - 1], 3),
    }


def measure(root, args):
    process = psutil.Process()
    baseline = process.memory_info().rss
    peak = baseline
    done = Event()

    def sample():
        nonlocal peak
        while not done.wait(0.01):
            peak = max(peak, process.memory_info().rss)

    monitor = Thread(target=sample, daemon=True)
    monitor.start()
    try:
        start = perf_counter()
        with Index(root, dictionary=args.dictionary) as index:
            opened = perf_counter()
            count = 0

            def rows():
                nonlocal count
                for row in load_documents(args.input, args.documents):
                    count += 1
                    yield row

            index.upsert_many(rows(), batch_size=args.batch_size)
            end = perf_counter()
            operations = {
                "hits": lambda: index.search(args.query, 10),
                "ids": lambda: index.search_ids(args.query, 10),
            }
            if args.facet:
                operations["faceted_hits"] = lambda: (
                    index.search_page(args.query, 10, facets=args.facet).hits
                )
            if not args.input:
                operations.update(
                    {
                        "kana_prefix": lambda: index.search("にんしょ", 10),
                        "kana_auto_ids": lambda: index.search_ids(
                            "にんしょ", 10, mode="auto"
                        ),
                        "multi_term": lambda: index.search("認証 ガイド", 10),
                        "romaji_prefix": lambda: index.search_ids("nin", 10),
                        "natural": lambda: index.search_ids(
                            "Python で認証する方法", 10, mode="natural"
                        ),
                        "phrase": lambda: index.search_ids(
                            "API ガイド", 10, mode="phrase"
                        ),
                        "fuzzy": lambda: index.search_ids("pyhton", 10, fuzzy=True),
                        "filtered": lambda: index.search_ids(
                            "認証", 10, filters={"project": 0}
                        ),
                        "suggest": lambda: index.suggest("にんしょ"),
                    }
                )
            timings = {
                name: latency(op, args.repeat) for name, op in operations.items()
            }
            peak = max(peak, process.memory_info().rss)
    finally:
        done.set()
        monitor.join()
    size = sum(p.stat().st_size for p in root.iterdir() if p.is_file())
    return {
        **vars(args),
        "documents": count,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "open_ms": round(1000 * (opened - start), 2),
        "index_seconds": round(end - opened, 3),
        "docs_per_second": round(count / (end - opened)),
        "size_mib": round(size / 2**20, 2),
        "baseline_rss_mib": round(baseline / 2**20, 2),
        "sampled_peak_rss_mib": round(peak / 2**20, 2),
        "latency": timings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    dataset = parser.add_mutually_exclusive_group()
    dataset.add_argument("--documents", type=int, default=10_000)
    dataset.add_argument(
        "--input", help="UTF-8 JSONL with body and optional id, title and metadata"
    )
    parser.add_argument("--query", default="認証")
    parser.add_argument(
        "--facet", action="append", help="metadata key to count (repeatable)"
    )
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument(
        "--dictionary", choices=("small", "core", "full"), default="core"
    )
    args = parser.parse_args()
    if min(args.documents, args.repeat, args.batch_size) < 1:
        parser.error("all numeric options must be positive")
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory), args), indent=2))
