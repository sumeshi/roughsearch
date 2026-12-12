"""Local search playground. Run with uv run --locked python demo/server.py."""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import asdict, astuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import zip_longest
from pathlib import Path
from time import perf_counter
from typing import cast
from urllib.parse import parse_qsl, urlsplit

import roughsearch as rs
from roughsearch.analysis import SplitMode
from roughsearch.index import SearchMode

MODES: tuple[SplitMode, ...] = ("A", "B", "C")
MAX_CHARACTERS = 20_000
ROOT = Path(__file__).parent
BOOKS = json.loads((ROOT / "books.json").read_text(encoding="utf-8"))


def load_passages() -> dict[str, list[str]]:
    passages: dict[str, list[str]] = {}
    with (ROOT / "documents.tsv").open(encoding="utf-8", newline="") as source:
        for title, text in csv.reader(source, delimiter="\t"):
            passages.setdefault(title, []).append(text)
    return passages


PASSAGES = load_passages()
# Show one excerpt per book on the first page, retaining their order within each work.
DOCUMENTS = [
    (BOOKS[title]["author"], title, text)
    for row in zip_longest(*PASSAGES.values())
    for title, text in zip(PASSAGES, row)
    if text is not None
]
# The opening example spans three sentences in two paragraphs.
opening = PASSAGES["ポラーノの広場"]
POLANO = opening[0] + "\n　" + opening[1] + opening[2]
EXAMPLES = [
    ("ポラーノの広場", POLANO),
    ("複合語", "東京都で検索エンジンを作った。"),
    ("地名", "関西国際空港で飛行機に乗った。"),
    ("日英混在", "Python から OAuth2 の認証トークンを更新する。"),
    ("活用形", "昨日は雨だったので、家で本を読んでいました。"),
]
QUERIES = ["青", "モリ", "いーは", "猫", "ねこ", "れもん", "そら", "月", "花", "猫 町"]

STATIC = {
    "/": ("index.html", "text/html"),
    "/tokens.css": ("tokens.css", "text/css"),
    "/tokens.js": ("tokens.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/roughsearch.svg": ("roughsearch.svg", "image/svg+xml"),
}


def analyze(text: str) -> list:
    if len(text) > MAX_CHARACTERS:
        raise ValueError("解析は20,000文字までです。")
    return [[astuple(token) for token in rs.analyze(text, mode=mode)] for mode in MODES]


def find_matches(
    text: str, query: str, mode: SearchMode = "prefix", fuzzy: bool = False
) -> list[tuple[str, int, int, float]]:
    if len(text) > MAX_CHARACTERS or len(query) > 100:
        raise ValueError("文章または検索語が長すぎます。")
    matcher = rs.compile(query, mode=mode, fuzzy=fuzzy)
    return [(m.kind, m.start, m.end, m.score) for m in matcher.matches(text)]


def runtime() -> dict:
    return {
        "version": rs.__version__,
        "maxCharacters": MAX_CHARACTERS,
        "documents": DOCUMENTS,
        "sources": {
            title: {"author": book["author"], "url": book["url"]}
            for title, book in BOOKS.items()
        },
        "queries": QUERIES,
        "examples": [
            {
                "label": label,
                "text": text,
                "tokens": analyze(text),
                "matches": {q: find_matches(text, q) for q in QUERIES},
            }
            for label, text in EXAMPLES
        ],
    }


def build_index() -> rs.Index:
    index = rs.Index()
    index.upsert_many(
        # Only the actual passage is searchable. Repeated book titles would
        # otherwise make e.g. a search for 猫 match every passage from 猫町.
        (i, "", body, {"author": author})
        for i, (author, _, body) in enumerate(DOCUMENTS)
    )
    return index


def run_query(index: rs.Index, params: dict[str, str]) -> dict:
    q = params.get("q", "")
    if len(q) > 100:
        raise ValueError("検索語は 100 文字までです。")
    author = params.get("author")
    filters = {"author": author} if author else None
    mode = cast(SearchMode, params.get("mode", "prefix"))
    fuzzy = params.get("fuzzy") == "1"
    start = perf_counter()
    page = index.search_page(
        q,
        limit=5,
        mode=mode,
        fuzzy=fuzzy,
        cursor=params.get("cursor"),
        facets=["author"],
        filters=filters,
    )
    elapsed = round((perf_counter() - start) * 1000, 2)
    # Keep alternatives and their counts current when the query changes
    # while an author is selected.
    authors = page.facets["author"]
    if author:
        authors = index.search_page(
            q, limit=1, mode=mode, fuzzy=fuzzy, facets=["author"]
        ).facets["author"]
        authors.setdefault(author, 0)
    hits = []
    for hit in page.hits:
        writer, title, body = DOCUMENTS[int(hit.id)]
        matched = hit.matches[0].text if hit.matches else ""
        hits.append(
            {
                "id": hit.id,
                "title": title,
                "body": body,
                "author": writer,
                "score": hit.score,
                "matches": [asdict(m) for m in hit.matches],
                "term": matched,
                "reading": rs.reading(matched),
                "roman": rs.romaji(matched),
            }
        )
    return {
        "version": rs.__version__,
        "count": len(DOCUMENTS),
        "total": page.total,
        "hits": hits,
        "ms": elapsed,
        "facets": authors,
        "cursor": page.next_cursor,
        "suggestions": index.suggest(q, limit=4, filters=filters) if q else [],
    }


class Server(ThreadingHTTPServer):
    index: rs.Index


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_POST(self) -> None:
        # Large Japanese inputs can exceed the HTTP request-line limit.
        url = urlsplit(self.path)
        if url.path not in ("/analyze", "/find"):
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= 4 * MAX_CHARACTERS:
                self.send_error(413)
                return
            text = self.rfile.read(length).decode("utf-8")
            if url.path == "/find":
                params = dict(parse_qsl(url.query, max_num_fields=3))
                result = {
                    "matches": find_matches(
                        text,
                        params.get("q", ""),
                        cast(SearchMode, params.get("mode", "prefix")),
                        params.get("fuzzy") == "1",
                    )
                }
            else:
                result = {"tokens": analyze(text)}
            data = json.dumps(result, ensure_ascii=False).encode()
        except ValueError:
            self.send_error(400)
            return
        self.respond(200, "application/json", data)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        status = 200
        if url.path in STATIC:
            filename, mime = STATIC[url.path]
            data = (ROOT / filename).read_bytes()
        elif url.path == "/runtime.json":
            mime = "application/json"
            data = json.dumps(runtime(), ensure_ascii=False).encode()
        elif url.path == "/search":
            mime = "application/json"
            try:
                params = dict(parse_qsl(url.query, max_num_fields=8))
                response = run_query(self.server.index, params)
            except ValueError as exc:
                response = {"error": str(exc)}
                status = 400
            data = json.dumps(response, ensure_ascii=False).encode()
        else:
            self.send_error(404)
            return
        self.respond(status, mime, data)

    def respond(self, status: int, mime: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with (
        build_index() as index,
        Server(("127.0.0.1", args.port), Handler) as server,
    ):
        server.index = index
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
