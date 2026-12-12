# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

[English](README.md) · [Python API](docs/index.md) · [DuckDB 版と CLI](docs/duckdb-ja.md)

Roughsearch は日本語と英語が混在する文書を検索する Python ライブラリです。Rust 拡張で Tantivy と Sudachi.rs を使い、Python プロセス内で解析と検索を行います。

## テキストを解析する、リストを検索する

```python
import roughsearch as rs

text = "東京都で検索エンジンを作った。"
assert rs.nouns(text) == ["東京都", "検索エンジン"]
assert rs.reading("認証") == "ニンショウ"
assert rs.romaji("認証") == "ninshou"

articles = [
    {"id": 1, "title": "OAuth2", "body": "認証トークンを更新する"},
    {"id": 2, "title": "Python", "body": "パッケージを公開する"},
]
assert rs.search("にんしょ", articles, fields=["body"]) == [articles[0]]
```

`rs.analyze(text)` は、表記、辞書形、正規化形、品詞、読み、文字位置を返します。`rs.search()` は一時的なインデックスを作り、元の文字列や辞書をスコア順に返します。

## 同じ文書を繰り返し検索する

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "認証トークンを更新する", title="OAuth2 認証", metadata={"team": "api"})
    index.add(2, "認証の手順")
    index.add(3, "申請の承認")

    assert index.search_ids("oauth2 nin") == [1]
    assert index.search_ids("認") == [1, 2, 3]
    assert index.count("認証", filters={"team": "api"}) == 1
    assert index.suggest("にんしょ") == ["認証"]

    hits = index.search("認証トークンを更新する方法を教えて", mode="natural")
    assert hits[0].id == 1
    print(hits[0].snippet)
```

`Index()` はメモリ上で動作します。`Index("articles.index")` を使うとディレクトリに保存できます。書き込みはすぐに検索に反映されます。

既定では最後の語に前方一致を使います。「認」で検索すると「認証」が「承認」より上に来ます。文書 1 はタイトルと本文の両方で一致するため、さらに加点されます。

| 用途 | 呼び出し方 |
|---|---|
| 検索窓で入力中の語を補完 | `index.suggest("にんしょ")` |
| 全語一致、いずれかの語に一致 | `mode="all"`、`mode="any"` |
| 文章から重要語を抽出して検索 | `mode="natural"` |
| 語順と隣接を指定 | `mode="phrase"` |
| タイプミスを許容 | `index.search("pyhton", fuzzy=True)` |
| 関連文書、検索理由 | `index.similar(1)`、`index.explain("認証", 1)` |

## 開発版を試す

Python 3.11 以上が必要です。`develop` のソースからビルドする場合は Rust 1.91 以上と [uv](https://docs.astral.sh/uv/) を用意し、リポジトリのルートで次のコマンドを実行してください。

```sh
uv run --locked --no-dev python
```

標準の辞書は SudachiDict Core です。Small、Full、ユーザー辞書の指定方法と、既存データからの再登録については [Python API](docs/index.md) を参照してください。DuckDB 版のクライアントと CLI、HTTP API は [追加オプション](docs/duckdb-ja.md) です。

## ライセンス

[MIT](LICENSE)。[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
