# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

[English](README-en.md) · [Python API](docs/index.md) · [DuckDB 版と CLI](docs/duckdb-ja.md)

Roughsearch は、日本語と英語が混在する文章を検索する Python ライブラリです。「認証」を「にんしょう」「ninshou」「認」でも検索できます。形態素解析には Sudachi.rs、全文検索には Tantivy を使い、どちらも Python のプロセス内で動作します。

[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop) · [デモの使い方](demo/README.md) · [トークンの色分け](docs/tokens.png) · [「青」の検索結果](docs/token-search.png) · [読みで検索](docs/playground.png)

## 開発版を試す

Python 3.11 以上に対応しています。[開発版の wheel](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop) を使う場合は、GitHub にログインして成功した実行を開き、OS に合う `packages-*` をダウンロードしてください。展開したフォルダーで次のコマンドを実行できます。Rust のインストールは不要です。

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

`[core]` は一般的な日本語向けです。辞書の容量を抑えたい場合は `[small]` に替えると、Small だけをインストールできます。辞書をすでに持っている場合は `[core]` を省略できます。

ソースからビルドする場合は Rust 1.91 以上と [uv](https://docs.astral.sh/uv/) を使います。`develop` ブランチを取得し、リポジトリのルートで次のコマンドを実行すると、Rust 拡張をビルドして Python を起動します。

```sh
uv run --locked --no-dev python
```

## 文字列を照合する

```python
import roughsearch as rs

text = "OAuth2の認証について"
assert rs.match("にんしょう", text)
assert rs.match("ログインAPI", "ログインAPIの設定")
assert rs.highlight("認", "認証と承認") == "<mark>認証</mark>と承<mark>認</mark>"
assert rs.highlight("ninshou", text) == "OAuth2の<mark>認証</mark>について"

matcher = rs.compile("さとうたろう")
names = ["佐藤太郎", "山田花子"]
assert list(filter(matcher.match, names)) == ["佐藤太郎"]
```

同じ検索語で複数の文字列を照合するときは、`rs.compile()` で検索語の解析結果を再利用できます。`matcher.score(text)` は文章全体のスコアを、`matcher.matches(text)` は一致した箇所ごとの文字位置、種類、スコアを返します。

```python
import roughsearch as rs

for match in rs.compile("青").matches("青、青い。"):
    print(match.text, match.kind, match.score)
# 青 exact 16.0
# 青い prefix 8.0
```

## 形態素解析とリストの検索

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
assert rs.rank("にんしょ", articles, key=lambda a: a["body"]) == [articles[0]]
assert rs.search("にんしょ", articles, fields=["body"]) == [articles[0]]
```

`rs.analyze(text)` は、表記、辞書形、正規化形、品詞、読み、文字位置を返します。

`rs.rank()` は各要素を直接採点し、ヒットした元の要素をスコア順に返します。`key` には検索対象の文字列を取り出す関数を渡せます。文書全体での単語の出現頻度やタイトルの重みを順位に反映したい場合は、一時的なインデックスを作る `rs.search()` を使います。

## 辞書からの用語抽出と表記の統一

```python
import roughsearch as rs

text = "パイソンとRustを使ってPythonのライブラリを作る"
terms = {"Python": ["パイソン"], "Rust": ["ラスト"]}
assert rs.extract(text, terms) == ["Python", "Rust"]

spellings = {"パイソン": "Python", "github": "GitHub"}
assert rs.replace("パイソンとＧｉｔＨｕｂ", spellings, variants=True) == "PythonとGitHub"
```

`rs.extract()` は別名を代表名にまとめて初出順に返します。出現箇所が必要な場合は `rs.Extractor(terms).matches(text)` を使えます。置換は単語の境界を守り、置換後の文字列は再処理しません。

## 重複候補を探す

```python
import roughsearch as rs

names = ["株式会社山田商店", "山田商店（株）", "ヤマダ商店"]
for pair in rs.duplicates(names):
    print(pair.left, pair.right, pair.reason, pair.score)
```

法人格の位置や略記、読み、単語の類似度から候補を挙げます。元のデータは変更しません。

## 同じ文書群を繰り返し検索する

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
| 検索結果で一緒に出てくる語と文書数を集計 | `index.cooccurrences("認証")` |
| 全語一致、いずれかの語に一致 | `mode="all"`、`mode="any"` |
| 文章から重要語を抽出して検索 | `mode="natural"` |
| 語順と隣接を指定 | `mode="phrase"` |
| タイプミスを許容 | `index.search("pyhton", fuzzy=True)` |
| 複数語にまたがる読み | `index.search("にんしょうとーくん")` |
| 画面上で強調する文字位置 | `hit.matches[0].start`、`hit.matches[0].end` |
| データベースの変更を反映 | `index.sync(documents, deleted_ids=[3])` |
| 関連文書、検索理由 | `index.similar(1)`、`index.explain("認証", 1)` |

## 価格で絞り込んでブランドごとの件数を集計する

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

## ブラウザで試す

[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop) で成功した実行から `roughsearch-offline` を取得し、展開して `roughsearch-playground.html` を開きます。ダウンロードには GitHub へのログインが必要です。

[デモ](demo/README.md)では、一つの検索欄で、入力した本文と、青空文庫の小説 10 作品から選んだ抜粋 100 件を同時に検索できます。初期表示の宮沢賢治『ポラーノの広場』で「青」を選ぶと、単語一致の「青」と前方一致の「青い」がスコアに応じた濃さになり、その下に 10 件の検索結果が表示されます。

本文はトークン別・品詞別に色分けできます。分割モード A・B・C を切り替えると、語の区切りとトークン数が変わります。

[![「青」で一致した本文の 2 か所と小説の抜粋](docs/token-search.png)](demo/README.md)

WebAssembly 版は、辞書の読み込みから検索までブラウザ内で実行します。Python 版をローカルで試すには、次のコマンドを実行して [http://127.0.0.1:8765](http://127.0.0.1:8765) を開きます。

```sh
uv run --locked --no-dev python demo/server.py
```

## 辞書とインデックス

辞書の自動選択順は Core、Small、Full です。固定する場合やユーザー辞書を使う場合は [辞書の選択](docs/index.md#辞書の選択) にあります。DuckDB 版のクライアント、CLI、HTTP API の導入方法は [追加オプション](docs/duckdb-ja.md) を参照してください。

0.2.0a3 では共起語集計とハイライト用に解析済みの語と文字位置を保存します。旧版のインデックスを使っている場合は、元の文書を新しいディレクトリに[一括登録](docs/index.md#保存と一括更新)してください。

## ライセンス

[MIT](LICENSE)。[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
