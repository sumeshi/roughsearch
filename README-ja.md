# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

[English](README.md) · [Python API](docs/index.md) · [DuckDB 版と CLI](docs/duckdb-ja.md)

Roughsearch は日本語と英語が混在する文書を検索する Python ライブラリです。Rust 拡張で Tantivy と Sudachi.rs を使い、Python プロセス内で解析と検索を行います。

[ブラウザで試す](demo/README.md) · [解析画面](docs/tokens.png) · [検索画面](docs/playground.png)

## 文字列を照合する

```python
import roughsearch as rs

text = "OAuth2の認証について"
assert rs.match("にんしょう", text)
assert rs.highlight("ninshou", text) == "OAuth2の<mark>認証</mark>について"

matcher = rs.compile("さとうたろう")
names = ["佐藤太郎", "山田花子"]
assert list(filter(matcher.match, names)) == ["佐藤太郎"]
```

`rs.match()` は1件ずつ照合します。同じ検索語を何度も使うときは `rs.compile()` で解析結果を再利用できます。`matcher.score(text)` は一致の強さを、`matcher.matches(text)` は原文の一致箇所を返します。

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
| 複数語にまたがる読み | `index.search("にんしょうとーくん")` |
| 画面上で強調する文字位置 | `hit.matches[0].start`、`hit.matches[0].end` |
| データベースの変更を反映 | `index.sync(documents, deleted_ids=[3])` |
| 関連文書、検索理由 | `index.similar(1)`、`index.explain("認証", 1)` |

## 価格で絞り込み、ブランド別に件数を集計する

```python
import roughsearch as rs

with rs.Index(weights={"title": 2.0}) as index:
    index.add(1, "通勤用", title="ワイヤレスイヤホン", metadata={"brand": "A", "price": 8900})
    index.add(2, "運動用", title="ワイヤレスイヤホン", metadata={"brand": "B", "price": 12500})
    page = index.search_page(
        "ワイヤレスイヤホン", filters={"price": {"lte": 10000}}, facets=["brand"]
    )
    assert page.total == 1 and page.facets["brand"] == {"A": 1}
```

`search_page()` は `group_by` で同じ記事の結果をまとめ、`next_cursor` で続きを取得できます。[Python API](docs/index.md) に日付の指定方法、検索順位、差分同期の例があります。

## 開発版を試す

Python 3.11 以上が必要です。`develop` のソースからビルドする場合は Rust 1.91 以上と [uv](https://docs.astral.sh/uv/) を用意し、リポジトリのルートで次のコマンドを実行してください。

```sh
uv run --locked --no-dev python
```

[デモ](demo/README.md)では形態素解析と文書検索を試せます。宮沢賢治『ポラーノの広場』の一節や入力した文章を、トークン別・品詞別に色分けします。A・B・C を切り替えて語の区切りとトークン数を比較したり、[本文を検索して一致スコアを濃淡で確認](docs/token-search.png)したりできます。WebAssembly 版は辞書と直接照合の処理をブラウザ内で実行します。

Python 版は `uv run --locked --no-dev python demo/server.py` で起動し、[http://127.0.0.1:8765](http://127.0.0.1:8765) で開きます。

0.2.0a2 で保存形式を変更しました。旧版のインデックスを使う場合は、元の文書を新しいディレクトリに再登録してください。

標準の辞書は SudachiDict Core です。Small、Full、ユーザー辞書の指定方法と、既存データからの再登録については [Python API](docs/index.md) を参照してください。DuckDB 版のクライアントと CLI、HTTP API は [追加オプション](docs/duckdb-ja.md) です。

## ライセンス

[MIT](LICENSE)。[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
