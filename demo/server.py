"""Local search playground. Run with uv run --locked python demo/server.py."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from typing import cast
from urllib.parse import parse_qsl, urlsplit

import roughsearch as rs
from roughsearch.index import SearchMode

DOCUMENTS = [
    (
        "ガイド",
        "OAuth2 認証トークンの更新",
        "有効期限が切れた認証トークンをリフレッシュする手順です。",
    ),
    (
        "リファレンス",
        "API キーによる認証",
        "リクエストヘッダーに API キーを指定する認証方式を解説します。",
    ),
    (
        "ガイド",
        "二段階認証の設定",
        "認証アプリとバックアップコードでアカウントを保護します。",
    ),
    (
        "FAQ",
        "ログインできない場合",
        "パスワードや認証コードが有効かどうかを確認してください。",
    ),
    (
        "リファレンス",
        "認証エラー一覧",
        "HTTP 401 と 403 の違いと対処方法を説明します。",
    ),
    (
        "ガイド",
        "Python SDK の導入",
        "Python から認証情報を読み込み、API に接続します。",
    ),
    (
        "FAQ",
        "認証メールが届かない",
        "迷惑メールフォルダとメールアドレスの入力内容を確認します。",
    ),
    (
        "ガイド",
        "シングルサインオン",
        "外部プロバイダーによる認証で複数のサービスを利用できます。",
    ),
    (
        "FAQ",
        "ログインできる端末の数",
        "一つのアカウントに登録できる端末は最大 5 台です。",
    ),
    (
        "連絡先",
        "佐藤太郎",
        "山田商店の営業担当。法人向けのお問い合わせを受け付けます。",
    ),
    ("連絡先", "斎藤美咲", "東京支店で開発者向けのサポートを担当しています。"),
    ("連絡先", "株式会社山田商店", "東京都渋谷区にある本店の住所と営業時間です。"),
    ("連絡先", "東京オフィス", "東京都千代田区のミーティングスペースへのアクセス。"),
    ("リファレンス", "Python の検索 API", "文字列の前方一致と読みを使った検索例です。"),
    ("ガイド", "Python で全文検索", "日本語と英語が混在する文書の索引を作成します。"),
    ("リファレンス", "REST API の仕様", "ページ分割と日付の範囲指定の使い方です。"),
    ("FAQ", "申請の承認にかかる時間", "通常は申請から 2 営業日以内にご連絡します。"),
    ("ガイド", "Rust で日本語を解析する", "Sudachi の辞書で名詞と読みを抽出します。"),
    (
        "ガイド",
        "ワイヤレスイヤホンの接続",
        "スマートフォンとイヤホンをペアリングします。",
    ),
    ("FAQ", "イヤホンから音が出ない", "接続先と音量の設定を確認してください。"),
]
ROOT = Path(__file__).parent
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/landscape.svg": ("landscape.svg", "image/svg+xml"),
}


def build_index() -> rs.Index:
    index = rs.Index()
    index.upsert_many(
        (i, title, body, {"category": category})
        for i, (category, title, body) in enumerate(DOCUMENTS)
    )
    return index


def run_query(index: rs.Index, params: dict[str, str]) -> dict:
    q = params.get("q", "")
    if len(q) > 100:
        raise ValueError("検索語は 100 文字までです。")
    category = params.get("category")
    filters = {"category": category} if category else None
    mode = cast(SearchMode, params.get("mode", "prefix"))
    fuzzy = params.get("fuzzy") == "1"
    start = perf_counter()
    page = index.search_page(
        q,
        limit=5,
        mode=mode,
        fuzzy=fuzzy,
        cursor=params.get("cursor"),
        facets=["category"],
        filters=filters,
    )
    elapsed = round((perf_counter() - start) * 1000, 2)
    # Keep alternatives and their counts current when the query changes
    # while a category is selected.
    categories = page.facets["category"]
    if category:
        categories = index.search_page(
            q, limit=1, mode=mode, fuzzy=fuzzy, facets=["category"]
        ).facets["category"]
        categories.setdefault(category, 0)
    hits = []
    for hit in page.hits:
        _, _, body = DOCUMENTS[int(hit.id)]
        matched = next(
            (m.text for m in hit.matches if m.field == "title"),
            hit.matches[0].text if hit.matches else "",
        )
        hits.append(
            {
                "id": hit.id,
                "title": hit.title,
                "body": body,
                "category": hit.metadata["category"],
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
        "facets": categories,
        "cursor": page.next_cursor,
        "suggestions": index.suggest(q, limit=4, filters=filters) if q else [],
    }


class Server(ThreadingHTTPServer):
    index: rs.Index


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        status = 200
        if url.path in STATIC:
            filename, mime = STATIC[url.path]
            data = (ROOT / filename).read_bytes()
        elif url.path == "/search":
            mime = "application/json"
            try:
                response = run_query(
                    self.server.index, dict(parse_qsl(url.query, max_num_fields=8))
                )
            except ValueError as exc:
                response = {"error": str(exc)}
                status = 400
            data = json.dumps(response, ensure_ascii=False).encode()
        else:
            self.send_error(404)
            return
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
