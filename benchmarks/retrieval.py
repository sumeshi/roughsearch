"""Reproducible retrieval smoke test. No downloaded documents required."""

import argparse
import json
import math
import re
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


def compare_meili(binary, rows, queries, repeat):
    """Only start an isolated temporary server on loopback."""
    import socket
    from urllib.error import URLError
    from urllib.request import Request, urlopen

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])

    def api(path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = Request(
            "http://" + host + path, data, headers={"Content-Type": "application/json"}
        )
        with urlopen(req, timeout=5) as response:
            return json.load(response)

    with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(
        [
            str(binary.resolve()),
            "--http-addr",
            host,
            "--no-analytics",
            "--log-level",
            "ERROR",
        ],
        cwd=tmp,
        stdout=subprocess.DEVNULL,
    ) as proc:
        try:
            deadline = time.monotonic() + 45
            while proc.poll() is None:
                try:
                    version = api("/version")
                    break
                except URLError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.1)
            else:
                raise RuntimeError("Meilisearch stopped during startup")
            print(
                "Meilisearch",
                version["pkgVersion"],
                "default settings, localhost HTTP",
            )

            def wait(task):
                while time.monotonic() < deadline:
                    status = api("/tasks/" + str(task["taskUid"]))
                    if status["status"] == "succeeded":
                        return
                    if status["status"] in ("failed", "canceled"):
                        raise RuntimeError(status)
                    time.sleep(0.05)
                raise TimeoutError("Meilisearch indexing timed out")

            wait(
                api(
                    "/indexes/roughsearch/documents?primaryKey=id",
                    [
                        {"id": id, "title": title, "body": body}
                        for id, title, body in rows
                    ],
                )
            )

            def search(q):
                result = api(
                    "/indexes/roughsearch/search",
                    {
                        "q": q,
                        "limit": 10,
                        "attributesToSearchOn": ["title", "body"],
                        "attributesToRetrieve": ["id"],
                    },
                )
                return [h["id"] for h in result["hits"]]

            evaluate(search, queries, repeat)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def check_sources():
    """Require a hit to contain the actual definition, not just the right file."""
    root = Path(__file__).resolve().parents[1]
    targets = [
        ("def add_file", "src/roughsearch/index.py"),
        ("def search_page", "src/roughsearch/index.py"),
        ("def chunks", "src/roughsearch/passages.py"),
        ("def filter_terms", "src/roughsearch/metadata.py"),
        ("def metadata_terms", "src/roughsearch/metadata.py"),
        ("def fuse", "src/roughsearch/retrieval.py"),
        ("fn document_id", "rust/lib.rs"),
        ("fn add_literals", "rust/analyzer.rs"),
        ("fn part_query", "rust/ranking.rs"),
        ("fn query", "rust/analyzer.rs"),
    ]
    sources = {}
    ranks = []
    with rs.Index() as index:
        for folder, pattern in [("src/roughsearch", "*.py"), ("rust", "*.rs")]:
            for file in sorted((root / folder).rglob(pattern)):
                name = file.relative_to(root).as_posix()
                sources[name] = file.read_text(encoding="utf-8")
                index.add_file(file, max_chars=1000, overlap=100)
        for query, name in targets:
            source = sources[name]
            # Generic functions may have type parameters after the name.
            definition = re.search(
                rf"^[ \t]*(?:pub )?({re.escape(query)})\s*[(\[<]",
                source,
                re.MULTILINE,
            )
            if definition is None:
                raise ValueError(f"missing definition for {query} in {name}")
            pos = definition.start(1)
            line = source.count("\n", 0, pos) + 1
            hits = index.search(
                query, mode="auto", limit=5, max_chars=4000, diversify=True
            )
            rank = 0
            for i, hit in enumerate(hits, 1):
                path = Path(hit.path).relative_to(root).as_posix()
                if hit.content != sources[path][hit.start : hit.end]:
                    raise ValueError(f"invalid citation for {query}")
                if (
                    path == name
                    and hit.line_start <= line <= hit.line_end
                    and hit.start <= pos and definition.end() <= hit.end
                ):
                    rank = i
                    break
            ranks.append(rank)
            print(query, name, line, "rank", rank or "miss")
        print(
            "source passages",
            index.stats().documents,
            "top 1",
            ranks.count(1),
            "top 5",
            sum(bool(r) for r in ranks),
            "of",
            len(ranks),
        )

    return ranks


def replay(events, mode="auto", limit=10, max_chars=4000):
    """Replay in chronological order. Report only aggregate metrics and row numbers."""
    if limit < 1 or max_chars < 1:
        raise ValueError("limit and max_chars must be positive")
    misses = []
    false_hits = []
    evidence_misses = []
    scores = []
    times = []
    negatives = 0
    evidence_count = 0
    active = set()
    with rs.Index() as index:
        for line, raw in enumerate(events, 1):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
                op = event["op"]
                if op == "upsert":
                    key = event["id"]
                    index.add(
                        key,
                        event["body"],
                        title=event.get("title", ""),
                        metadata=event.get("metadata"),
                    )
                    active.add(key)
                    continue
                if op == "delete":
                    index.delete(event["id"])
                    active.discard(event["id"])
                    continue
                if op != "query":
                    raise ValueError
                start = time.perf_counter()
                hits = index.search(
                    event["query"],
                    mode=mode,
                    limit=limit,
                    max_chars=max_chars,
                    filters=event.get("filters"),
                )
                times.append(1000 * (time.perf_counter() - start))
                if "relevant" not in event:
                    if "evidence" in event:
                        raise ValueError
                    continue
                labels = event["relevant"]
                if not isinstance(labels, list) or any(
                    type(i) not in (str, int) or i not in active for i in labels
                ):
                    raise ValueError
                expected = set(labels)
                if not expected:
                    if "evidence" in event:
                        raise ValueError
                    negatives += 1
                    if hits:
                        false_hits.append(line)
                    continue
                ids = [hit.id for hit in hits]
                scores.append(metrics(ids, expected, limit))
                if not expected.issubset(ids):
                    misses.append(line)
                if "evidence" in event:
                    evidence = event["evidence"]
                    if not isinstance(evidence, str) or not evidence.strip():
                        raise ValueError
                    evidence_count += 1
                    if not any(
                        h.id in expected and evidence in h.content for h in hits
                    ):
                        evidence_misses.append(line)
            except (TypeError, KeyError, ValueError) as error:
                raise ValueError(
                    f"invalid history event at line {line} ({type(error).__name__})"
                ) from None
    if not times:
        raise ValueError("history has no queries")
    return {
        "queries": len(times),
        "positive_queries": len(scores),
        "negative_queries": negatives,
        "limit": limit,
        "max_chars": max_chars,
        "recall": sum(s[0] for s in scores) / len(scores) if scores else None,
        "mrr": sum(s[1] for s in scores) / len(scores) if scores else None,
        "ndcg": sum(s[2] for s in scores) / len(scores) if scores else None,
        "evidence_queries": evidence_count,
        "missing_evidence_lines": evidence_misses,
        "incomplete_lines": misses,
        "false_positive_lines": false_hits,
        "median_ms": round(median(times), 3),
        "p95_ms": round(sorted(times)[math.ceil(0.95 * len(times)) - 1], 3),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="prefix")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--meilisearch", type=Path, help="Path to a local Meilisearch executable"
    )
    parser.add_argument(
        "--sources",
        action="store_true",
        help="Also evaluate source citations on this checkout",
    )
    parser.add_argument(
        "--history", type=Path, help="Replay local JSONL events in memory and exit"
    )
    parser.add_argument(
        "--limit", type=int, default=10, help="History replay result limit"
    )
    parser.add_argument(
        "--max-chars", type=int, default=4000, help="History replay content budget"
    )
    args = parser.parse_args()
    if args.history:
        if args.meilisearch or args.sources:
            parser.error("--history runs locally with Roughsearch only")
        with args.history.open(encoding="utf-8") as events:
            print(
                json.dumps(
                    replay(events, args.mode, args.limit, args.max_chars), indent=2
                )
            )
        return
    if args.sources:
        check_sources()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    rows, queries = corpus()
    with rs.Index() as index:
        index.upsert_many(rows)
        print(rs.__version__, args.mode, len(rows), len(queries))
        evaluate(
            lambda q: index.search_ids(q, 10, mode=args.mode), queries, args.repeat
        )
    if args.meilisearch:
        compare_meili(args.meilisearch, rows, queries, args.repeat)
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
                    check=False,  # ripgrep returns 1 when there are no matches.
                    capture_output=True,
                    text=True,
                )
                if proc.returncode not in (0, 1):
                    proc.check_returncode()
                return [
                    rows[int(line.split(":", 1)[0]) - 1][0]
                    for line in proc.stdout.splitlines()
                ]

            print("ripgrep literal, file order, includes process startup")
            evaluate(literal, queries, args.repeat)


if __name__ == "__main__":
    main()
