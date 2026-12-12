from __future__ import annotations

import argparse
import json
from pathlib import Path

from roughsearch.defaults import DEFAULT_LANGUAGE


def app() -> None:
    parser = argparse.ArgumentParser(
        prog="roughsearch", description="DuckDB commands (requires roughsearch[duckdb])"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("db_path")
    init_parser.add_argument("--language", default=DEFAULT_LANGUAGE)

    add_parser = subparsers.add_parser("add")
    add_parser.add_argument("db_path")
    add_parser.add_argument("path")
    add_parser.add_argument("--glob", default=None)
    add_parser.add_argument("--language", default=None)

    serve_parser = subparsers.add_parser("serve")
    serve_parser.add_argument("db_path")
    serve_parser.add_argument("--language", default=None)
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)

    search_parser = subparsers.add_parser("search")
    search_parser.add_argument("db_path")
    search_parser.add_argument("query")
    search_parser.add_argument("--language", default=None)
    search_parser.add_argument("--limit", type=int, default=20)

    stats_parser = subparsers.add_parser("stats")
    stats_parser.add_argument("db_path")

    reindex_parser = subparsers.add_parser("reindex")
    reindex_parser.add_argument("db_path")

    reanalyze_parser = subparsers.add_parser("reanalyze")
    reanalyze_parser.add_argument("db_path")

    dump_parser = subparsers.add_parser("dump")
    dump_parser.add_argument("db_path")
    dump_parser.add_argument("--language", default=None)
    dump_parser.add_argument("--limit", type=int, default=20)

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("text", nargs="?", default=None)
    inspect_parser.add_argument("--language", default=DEFAULT_LANGUAGE)
    inspect_parser.add_argument("--title", default="")
    inspect_parser.add_argument("--file", default=None)

    args = parser.parse_args()

    try:
        from roughsearch import Client
    except ImportError as exc:
        parser.error(str(exc))

    def open_client(language: str | None = None) -> Client:
        try:
            return Client(args.db_path, language=language, create=False)
        except FileNotFoundError:
            parser.error(f"database not initialized: {args.db_path}. run `roughsearch init {args.db_path}` first")

    if args.command == "init":
        with Client(args.db_path, language=args.language, create=True):
            pass
        return
    if args.command == "add":
        with open_client(args.language) as rs:
            try:
                count = rs.add_path(args.path, glob=args.glob, language=args.language, progress=True)
            except FileNotFoundError as exc:
                parser.error(str(exc))
            except NotADirectoryError as exc:
                parser.error(str(exc))
            rs.reindex(progress=True)
            print(f"added {count} documents and rebuilt index")
        return
    if args.command == "serve":
        import uvicorn

        from roughsearch.api.app import create_app
        from roughsearch.core import detect_language

        language = args.language or detect_language(args.db_path) or DEFAULT_LANGUAGE
        try:
            app_instance = create_app(args.db_path, language=language)
        except FileNotFoundError:
            parser.error(f"database not initialized: {args.db_path}. run `roughsearch init {args.db_path}` first")
        uvicorn.run(app_instance, host=args.host, port=args.port)
        return
    if args.command == "search":
        with open_client() as rs:
            result = rs.search(args.query, language=args.language, limit=args.limit)
            print(result.model_dump_json(indent=2, ensure_ascii=False))
        return
    if args.command == "stats":
        with open_client() as rs:
            print(json.dumps(rs.stats(), ensure_ascii=False, indent=2))
        return
    if args.command == "reindex":
        with open_client() as rs:
            rs.reindex(progress=True)
        return
    if args.command == "reanalyze":
        with open_client() as rs:
            rs.reanalyze(progress=True)
        return
    if args.command == "dump":
        with open_client() as rs:
            print(json.dumps(rs.list_documents(language=args.language, limit=args.limit), ensure_ascii=False, indent=2))
        return
    if args.command == "inspect":
        from roughsearch.core import inspect_analysis

        body = args.text or ""
        if args.file:
            body = Path(args.file).read_text(encoding="utf-8")
        print(
            json.dumps(
                inspect_analysis(title=args.title, body=body, language=args.language),
                ensure_ascii=False,
                indent=2,
            )
        )
        return
