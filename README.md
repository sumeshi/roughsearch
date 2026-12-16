# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch（ラフサーチ）" width="340">

[English](README-en.md)

Roughsearch は、日本語と英語に対応した Python の検索ライブラリです。検索サーバーを用意せずに、手元のリストや文書を検索できます。

`rank()` に検索語とリストを渡すと、一致した項目がスコアの高い順に返ります。

```python
import roughsearch as rs

titles = ["申請の承認", "二段階認証の設定", "パスワードの変更"]

print(rs.rank("認", titles))
# ['二段階認証の設定', '申請の承認']

print(rs.rank("にんしょ", titles))
# ['二段階認証の設定']

print(rs.rank("ninshou", titles))
# ['二段階認証の設定']
```

「認」で検索すると、前方一致の「認証」が部分一致の「承認」より上位に来ます。ひらがなやローマ字で読みを途中まで入力しても検索できます。

検索欄に入力候補を表示したり、記事の本文から一致した箇所を抜粋したりできます。日本語の文章から名詞だけを取り出すこともできます。

## インストール

このページの例には Python 3.11 以上と Roughsearch の開発版（0.2.0a3）を使います。

GitHub にログインし、[開発版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** からお使いの OS 用の `packages-*` をダウンロードし、展開したフォルダーで次のコマンドを実行します。

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

`[core]` で日本語辞書も一緒にインストールされます。容量を抑えたい場合は `[small]`、人名や地名などの固有名詞を多く扱う場合は `[full]` を選べます。

## 使い方

| 用途 | 呼び出し方 | 戻り値 |
| --- | --- | --- |
| 文字列に検索語が含まれるか調べる | `rs.match(query, text)` | `True` / `False` |
| リストから候補を選ぶ | `rs.rank(query, items)` | 一致した元の要素をスコア順に並べたリスト |
| 記事のタイトルと本文をまとめて検索する | `rs.search(query, articles)` | 一致した記事のリスト |
| 登録済みの記事を繰り返し検索する | `index.search(query)` | ID、スコア、抜粋などを含む検索結果 |

### 文字列を照合する

読みで検索した場合も、元の文章のどこが一致したかを表示できます。

```python
import roughsearch as rs

text = "二段階認証の設定"
print(rs.match("にんしょ", text))      # True
print(rs.highlight("にんしょ", text))  # 二段階<mark>認証</mark>の設定
```

### リストから記事を探す

`rank()` の `key` には、各要素から検索する文字列を取り出す関数を渡します。記事の ID や本文はそのまま残るので、結果から必要な項目を取り出せます。

```python
import roughsearch as rs

articles = [
    {"id": 1, "title": "二段階認証の設定", "body": "アプリで認証を有効にします。"},
    {"id": 2, "title": "認証コードが届かない", "body": "認証コードを再送してください。"},
]

for article in rs.rank("にんしょ", articles, key=lambda a: a["title"]):
    print(article["id"], article["title"])
# 1 二段階認証の設定
# 2 認証コードが届かない

for article in rs.search("再送", articles):
    print(article["id"], article["title"])
# 2 認証コードが届かない
```

「再送」は 2 件目の本文にだけ含まれています。`rs.search()` は既定で `title` と `body` の両方を検索します。記事の項目名が異なる場合は `fields=["name", "description"]` のように指定できます。

上位 5 件だけを取得するには、`rs.search("認証", articles, limit=5)` のように指定します。`rank()` でも `limit` を使えます。

### 検索条件を変える

空白で区切ると、すべての語を含む記事を検索します。最後の語は途中まで入力しても一致します。特定の語を除くには、先頭に `-` を付けます。

| 検索語 | オプション | 上の例で一致する記事 |
| --- | --- | --- |
| `にんしょ` | 既定 | 両方 |
| `認証 コード` | 既定 | 認証コードが届かない |
| `認証 -コード` | 既定 | 二段階認証の設定 |
| `設定 コード` | `mode="any"` | 両方（どちらかの語を含む） |
| `認証 設定` | `mode="all"` | 二段階認証の設定 |
| `認証 設定` | `mode="phrase"` | 該当なし（「認証」と「設定」の間に「の」があるため） |

`mode="all"` は各語の完全一致を求めます。`mode="phrase"` では指定した順に語が隣り合う場合だけ一致します。質問文から重要な語を選んで検索する場合は `mode="natural"` を使います。

入力ミスを許容するには `fuzzy=True` を指定します。

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## 記事の検索機能を作る

検索欄に文字を入力するたびに同じ記事を検索する場合は、あらかじめ `Index` に記事を登録しておきます。

### 検索候補と一致箇所を表示する

`suggest()` は入力途中の文字から候補を返します。`search()` では、タイトルと一緒に一致箇所を強調した本文の抜粋を表示できます。

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "アプリで認証を有効にします。", title="二段階認証の設定")
    index.add(2, "認証コードを再送してください。", title="認証コードが届かない")

    print(index.suggest("にんしょ"))
    # ['認証']

    for hit in index.search("認証 コード"):
        print(hit.id, hit.title)
        print(hit.snippet)
    # 2 認証コードが届かない
    # <mark>認証コード</mark>を再送してください。
```

### 記事を保存し、カテゴリで絞り込む

`Index()` に登録した記事は閉じると消えます。保存先を指定すれば、次回は同じディレクトリを開くだけで検索できます。

```python
from roughsearch import Index

with Index("articles.index") as index:
    index.upsert_many([
        (1, "二段階認証の設定", "アプリで認証を有効にします。", {"category": "設定"}),
        (2, "認証コードが届かない", "認証コードを再送してください。", {"category": "トラブル"}),
    ])

with Index("articles.index") as index:
    print(index.search_ids("認証", filters={"category": "設定"}))
    # [1]

    page = index.search_page("認証", facets=["category"])
    print(page.total, sorted(page.facets["category"].items()))
    # 2 [('トラブル', 1), ('設定', 1)]
```

`upsert_many()` には ID、タイトル、本文、メタデータの順で渡します。同じ ID で登録すると記事全体を更新できます。記事を削除するには `index.delete(2)` のように ID を指定します。

検索結果の横にカテゴリ別の件数を表示するには `facets` を使います。次のページを取得するには、同じ検索条件で `cursor=page.next_cursor` を渡します。最後のページでは `next_cursor` が `None` になります。

## 日本語の解析

文章の解析だけでも使えます。たとえば「東京都」を一つの名詞として取り出すか、「東京」と「都」に分けるかを選べます。

```python
import roughsearch as rs

text = "東京都で検索エンジンを作った。"
print(rs.nouns(text))            # ['東京都', '検索エンジン']
print(rs.nouns(text, mode="A"))  # ['東京', '都', '検索', 'エンジン']
print(rs.reading("東京都"))      # トウキョウト
print(rs.romaji("認証"))         # ninshou
```

助詞や記号も含めて分割するには `rs.tokenize(text)`、単語ごとの品詞や原形、読み、文中の位置を調べるには `rs.analyze(text)` を使います。

## ブラウザで試す

Python をインストールせずに、自分の文章や青空文庫の小説から選んだ 100 件の抜粋を検索できます。単語ごとに色が付き、検索語との一致度が高いほど濃く表示されます。

GitHub にログインし、[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** の `roughsearch-offline` をダウンロードして展開し、`roughsearch-playground.html` を開きます。

[<img src="docs/token-search.png" alt="「青」と「青い」の一致箇所と小説の検索結果" width="560">](docs/token-search.png)

## 検索速度の目安

短い例文を `Index` に登録し、「認証」で検索して上位 10 件の抜粋を取得しました。検索時間は初回を除く 30 回の中央値です。

| 文書数 | 登録時間 | 検索時間 | 最大メモリ使用量 |
| ---: | ---: | ---: | ---: |
| 10,000 | 1.11 s | 0.43 ms | 141 MiB |
| 100,000 | 9.68 s | 1.31 ms | 151 MiB |

Linux（4 vCPU）、Python 3.13、Core 辞書で[計測](benchmarks/measure.py)しました。メモリ使用量は計測中に観測したプロセス全体の最大値です。文書の長さや検索語によって結果は変わります。

## ライセンス

Roughsearch は [MIT ライセンス](LICENSE)、[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
