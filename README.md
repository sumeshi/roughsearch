# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch（ラフサーチ）" width="400">

[English](README-en.md) · [Python API](docs/index.md) · [ブラウザで試す](#ブラウザで試す)

Roughsearch は、**日本語と英語が混在する文章を検索する Python ライブラリ**です。
たとえば、`oauth2 nin` と入力すると「OAuth2の認証エラー」という記事が見つかります。

形態素解析には [Sudachi.rs](https://github.com/WorksApplications/sudachi.rs)、全文検索には [Tantivy](https://github.com/quickwit-oss/tantivy) を使います。どちらも Python のプロセス内で動作するため、検索サーバーは不要です。

## 主な機能

- **読みと表記ゆれ**　「にんしょう」や「ninshou」で「認証」が見つかります。大文字と小文字、全角と半角は区別しません。
- **あいまい検索**　`fuzzy=True` を指定すると、`pyhton` のような入力ミスがあっても `Python` が見つかります。
- **サジェストとハイライト**　入力中の文字から検索候補を取得し、検索結果では一致した箇所を強調できます。
- **形態素解析**　文章を単語に分割し、各語の品詞や読みを取得できます。名詞だけを取り出すこともできます。

## クイックスタート

### 1. インストール

Python 3.11 以上が必要です。開発版のビルド済みパッケージを使えば、Rust のインストールは不要です。

1. GitHub にログインし、[開発版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop)から成功した実行を開きます。
2. **Artifacts** から OS に合う `packages-*` をダウンロードし、展開します。
3. 展開したディレクトリで次のコマンドを実行します。

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

`[core]` を指定すると、[日本語辞書](docs/index.md#辞書の選択)の SudachiDict Core もインストールされます。Rust と uv があれば[ソースからビルド](docs/index.md#開発と計測)できます。

### 2. リストを検索する

`rank()` に検索語と記事タイトルのリストを渡すと、一致したタイトルがスコアの高い順に返ります。

```python
import roughsearch as rs

titles = ["申請の承認", "OAuth2の認証エラー", "パスワードの変更"]

print(rs.rank("認", titles))
# ['OAuth2の認証エラー', '申請の承認']

print(rs.rank("にんしょ", titles))
# ['OAuth2の認証エラー']
```

「認」で検索すると、前方一致の「認証」が部分一致の「承認」より上位に来ます。読みを「にんしょ」まで入力すると、漢字に変換する前に「認証」に絞り込めます。

### 3. 記事を登録して検索する

同じ文書を繰り返し検索する場合は `Index` を使います。記事を登録すると、`suggest()` で入力候補を、`search()` で一致箇所を含む抜粋を取得できます。

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "申請の承認")
    index.add(2, "OAuth2の認証エラー")
    index.add(3, "二段階認証の設定")

    print(index.suggest("にんしょ"))
    # ['認証']

    for hit in index.search("oauth2 nin"):
        print(hit.id, hit.snippet)
    # 2 <mark>OAuth2</mark>の<mark>認証</mark>エラー
```

`Index()` はメモリ上にインデックスを作ります。次回の起動時にも使うには、`Index("articles.index")` のように保存先を指定します。

## 形態素解析

`tokenize()` で単語に分割し、`nouns()` で名詞だけを取り出せます。`OAuth2` や `Node.js` は一語として扱います。

```python
import roughsearch as rs

text = "OAuth2で認証する"
print(rs.tokenize(text))  # ['OAuth2', 'で', '認証', 'する']
print(rs.nouns(text))     # ['OAuth2', '認証']
print(rs.reading("認証"))  # ニンショウ
```

## ブラウザで試す

[デモ](demo/README.md)では、入力した文章と青空文庫の小説 10 作品から選んだ 100 件の抜粋を同時に検索できます。
宮沢賢治『ポラーノの広場』で「青」を検索すると、完全一致の「青」は濃く、前方一致の「青い」は薄く表示されます。

GitHub にログインし、[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop)で成功した実行を開きます。`roughsearch-offline` をダウンロードして展開し、`roughsearch-playground.html` をブラウザで開いてください。

[<img src="docs/token-search.png" alt="「青」で検索した本文のハイライトと小説の検索結果" width="600">](docs/token-search.png)

## ドキュメント

- **検索**　[文字列の照合](docs/index.md#文字列の照合) · [リストや辞書の検索](docs/index.md#一時的な検索) · [検索モード](docs/index.md#検索モード) · [検索順位](docs/index.md#順位と検索理由)
- **インデックス**　[保存と一括更新](docs/index.md#保存と一括更新) · [絞り込み](docs/index.md#絞り込みと検索結果) · [集計とページ送り](docs/index.md#集計とページ送り)
- **テキスト処理**　[日本語の解析](docs/index.md#日本語の解析) · [用語の抽出と置換](docs/index.md#辞書による抽出と置換) · [重複候補の検出](docs/index.md#重複候補の検出)
- **DuckDB 版**　[Python クライアント、CLI、HTTP API](docs/duckdb-ja.md)

## ライセンス

Roughsearch は [MIT ライセンス](LICENSE)、[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
