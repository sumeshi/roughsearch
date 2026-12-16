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

「認」で検索すると、「承認」よりも、先頭の文字が一致する「認証」が上位に来ます。読みをひらがなやローマ字で途中まで入力しても検索できます。

入力ミスを許容するには `fuzzy=True` を指定します。

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## インストール

このページの例には Python 3.11 以上と Roughsearch の開発版（0.2.0a3）を使います。

GitHub にログインし、[開発版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** からお使いの OS 用の `packages-*` をダウンロードし、展開したフォルダーで次のコマンドを実行します。

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

## 記事のタイトルで検索する

辞書のリストを検索するときは、`key` で検索対象を指定します。タイトルだけを検索しても、結果には記事の ID が残ります。

```python
import roughsearch as rs

articles = [
    {"id": 1, "title": "二段階認証の設定"},
    {"id": 2, "title": "パスワードの変更"},
]

print(rs.rank("にんしょう", articles, key=lambda article: article["title"]))
# [{'id': 1, 'title': '二段階認証の設定'}]
```

## 検索候補と一致箇所を表示する

同じ記事を繰り返し検索するなら、`Index` に登録しておきます。`suggest()` で入力中の候補を、`search()` で一致箇所を含む抜粋を取得できます。

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "二段階認証の設定")
    index.add(2, "認証コードが届かない")

    print(index.suggest("にんしょ"))
    # ['認証']

    for hit in index.search("認証 コード"):
        print(hit.id, hit.snippet)
    # 2 <mark>認証コード</mark>が届かない
```

次回の起動時も同じ文書を検索するには、`Index("articles.index")` のように保存先を指定します。

## 日本語の文章から名詞を取り出す

```python
import roughsearch as rs

text = "東京で電車に乗る。"
print(rs.nouns(text))     # ['東京', '電車']
print(rs.tokenize(text))  # ['東京', 'で', '電車', 'に', '乗る', '。']
print(rs.reading("東京"))  # トウキョウ
```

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
