"""Reproducible retrieval smoke test. No downloaded documents required."""

import argparse
import json
import math
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import median

import roughsearch as rs

# Synthetic examples for five common retrieval tasks.
CASES = [
    ("code", "def getUserById(user): pass", "get id"),
    ("code", "def search_documents(query): pass", "search documents"),
    ("code", "raise HTTPConnectionError()", "http error"),
    ("logs", "2026-12-12T10:30:00Z import finished", "2026-12-12"),
    ("logs", "render failed 0x80070005", "80070005"),
    ("docs", "Edit src/roughsearch/index.py to change the default.", "index.py"),
    ("docs", "検索結果の表示件数は limit で指定します。", "検索結果 表示件数"),
    ("memory", "今後の会議は毎週水曜日に変更した。", "会議は何曜日に変更しましたか"),
    (
        "memory",
        "Use plum as the project theme color.",
        "what color is the project theme",
    ),
    ("faq", "返品には購入時のレシートが必要です。", "返品に必要なものは何ですか"),
    (
        "faq",
        "Change the notification settings in your profile.",
        "notificaton settings",
    ),
]


def metrics(ids, relevant, k=10):
    gains = [int(i in relevant) for i in ids[:k]]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return (
        sum(gains) / len(relevant),
        1 / (1 + gains.index(1)) if any(gains) else 0,
        sum(g / math.log2(i + 2) for i, g in enumerate(gains)) / ideal,
    )


def corpus():
    data = json.loads(
        Path(__file__).with_name("relevance.json").read_text(encoding="utf-8")
    )
    distractors = [
        ["settings", "Settings", "Change privacy settings in your account."],
        ["map", "Map", "Display map coordinates on the map."],
        ["tokyo", "東京会議室", "東京の会議の予定です。"],
        ["osaka", "大阪会議室", "大阪の会議の予定です。"],
        ["exchange", "交換", "交換に必要な書類はこちらです。"],
        ["by-name", "User profile", "def getUserByName(name): pass"],
    ]
    rows = (
        distractors
        + data["documents"]
        + [[str(i), "", text] for i, (_, text, _) in enumerate(CASES)]
    )
    queries = [(q["query"], set(q["relevant"])) for q in data["queries"]]
    queries.extend((q, {str(i)}) for i, (_, _, q) in enumerate(CASES))
    # The demo build checks these passages against all ten publisher texts.
    # Literal targets deliberately include compounds (e.g. 虎 in 猛虎).
    samples = Path(__file__).parents[1] / "demo" / "documents.tsv"
    passages = [
        line.split("\t", 1)[1]
        for line in samples.read_text(encoding="utf-8").splitlines()
    ]
    rows.extend([f"book{i}", "", body] for i, body in enumerate(passages))
    for query, target in [
        ("いーは", "イーハトーヴォ"),
        ("もりーお", "モリーオ"),
        ("れもん", "檸檬"),
        ("ねこ", "猫"),
        ("青いそら", "青いそら"),
        ("きつね", "狐"),
        ("くも", "蜘蛛"),
        ("月", "月"),
        ("とら", "虎"),
        ("ぶどう", "葡萄"),
        ("森", "森"),
    ]:
        queries.append(
            (
                query,
                {id for id, title, text in rows if target in text or target in title},
            )
        )
    judgments = {}
    for query, ids in queries:
        judgments.setdefault(query, set()).update(ids)
    return rows, list(judgments.items())


def evaluate(search, queries, repeat):
    timings = []
    results = []
    misses = []
    for query, expected in queries:
        ids = search(query)
        results.append(metrics(ids, expected))
        if not expected.issubset(ids[:10]):
            misses.append(query)
        for _ in range(repeat):
            start = time.perf_counter()
            search(query)
            timings.append(1000 * (time.perf_counter() - start))
    negatives = ["名古屋 会議", "car", "missing settings", "星間飛行"]
    print("false positives on negative queries", [q for q in negatives if search(q)])
    print(
        dict(
            zip(
                ("Recall@10", "MRR@10", "nDCG@10"),
                [round(sum(c) / len(c), 3) for c in zip(*results)],
            )
        ),
        "median/p95 ms",
        round(median(timings), 3),
        round(sorted(timings)[math.ceil(0.95 * len(timings)) - 1], 3),
        "misses",
        misses,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="prefix")
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    rows, queries = corpus()
    with rs.Index() as index:
        index.upsert_many(rows)
        print(rs.__version__, args.mode, len(rows), len(queries))
        evaluate(
            lambda q: index.search_ids(q, 10, mode=args.mode), queries, args.repeat
        )
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED,title,body)")
        db.executemany("INSERT INTO docs VALUES (?,?,?)", rows)

        def fts(q):
            expr = " AND ".join(
                '"' + term.replace('"', '""') + '"*' for term in q.split()
            )
            return [
                r[0]
                for r in db.execute(
                    "SELECT id FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT 10",
                    (expr,),
                )
            ]

        print("SQLite FTS5 unicode61 prefix AND")
        evaluate(fts, queries, args.repeat)
    if shutil.which("rg"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.tsv"
            path.write_text(
                "".join("\t".join(row[1:]) + "\n" for row in rows), encoding="utf-8"
            )

            def literal(q):
                proc = subprocess.run(
                    ["rg", "-niF", "-m", "10", "--", q, str(path)],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode > 1:
                    proc.check_returncode()
                return [
                    rows[int(line.split(":", 1)[0]) - 1][0]
                    for line in proc.stdout.splitlines()
                ]

            print("ripgrep literal, file order, includes process startup")
            evaluate(literal, queries, args.repeat)


if __name__ == "__main__":
    main()
