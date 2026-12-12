# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch" width="400">

[日本語](README.md) · [Python API (Japanese)](docs/index.md) · [Browser demo](#browser-demo)

Roughsearch is a **Python library for searching Japanese and English text together**.
For example, the query `oauth2 nin` finds the article “OAuth2の認証エラー” because `nin` is the start of the reading of 認証 (*ninshou*).

[Sudachi.rs](https://github.com/WorksApplications/sudachi.rs) handles Japanese tokenization and [Tantivy](https://github.com/quickwit-oss/tantivy) provides full-text search. Both run inside the Python process, so you can use Roughsearch without a search server.

## Features

- **Readings and spelling variants.** Find 認証 by typing にんしょう or `ninshou`. Search ignores differences in case and character width.
- **Fuzzy search.** Set `fuzzy=True` to find `Python` even when someone types `pyhton`.
- **Suggestions and highlighting.** Complete a partial reading and highlight matches in the original text.
- **Japanese text analysis.** Split text into words, inspect readings and parts of speech, or extract just the nouns.

## Quick start

### 1. Install Roughsearch

The development build requires Python 3.11 or later. Prebuilt wheels include the Rust extension.

1. Sign in to GitHub and open a successful [wheel build](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop).
2. Under **Artifacts**, download the `packages-*` archive for your operating system and extract it.
3. Run this command in the extracted directory.

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

The `[core]` extra installs the SudachiDict Core dictionary. Use `[small]` for a smaller dictionary or `[full]` for more proper names. To [build from source](docs/index.md#開発と計測), use Rust 1.91 or later and [uv](https://docs.astral.sh/uv/).

### 2. Search a list

Pass a query and a list of article titles to `rank()`. It returns the matching titles in descending score order.

```python
import roughsearch as rs

titles = ["申請の承認", "OAuth2の認証エラー", "パスワードの変更"]

print(rs.rank("認", titles))
# ['OAuth2の認証エラー', '申請の承認']

print(rs.rank("にんしょ", titles))
# ['OAuth2の認証エラー']
```

For 認, the prefix match in 認証 ranks above the substring match in 承認. Typing the partial reading にんしょ narrows the results to 認証 before the user converts the input to kanji.

### 3. Index and search articles

Use `Index` to run multiple queries over the same documents. Once you add the articles, `suggest()` offers completions and `search()` returns hits with highlighted snippets.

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

`Index()` builds an in-memory index. Pass a directory such as `Index("articles.index")` to reuse it across runs.

## Japanese text analysis

Use `tokenize()` to split text into words and `nouns()` to extract only the nouns. Identifiers such as `OAuth2` and `Node.js` stay intact.

```python
import roughsearch as rs

text = "OAuth2で認証する"
print(rs.tokenize(text))  # ['OAuth2', 'で', '認証', 'する']
print(rs.nouns(text))     # ['OAuth2', '認証']
print(rs.reading("認証"))  # ニンショウ
```

## Browser demo

The [playground](demo/README.md) searches your text and 100 passages from ten works of Japanese fiction in Aozora Bunko.
Search for 青 in Kenji Miyazawa’s *ポラーノの広場* to see the exact match 青 highlighted more strongly than the prefix match 青い.

Sign in to GitHub and open a successful [browser build](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop). Download and extract `roughsearch-offline`, then open `roughsearch-playground.html` in your browser.

[<img src="docs/token-search.png" alt="Matches for 青 in the editor and ranked passages" width="600">](docs/token-search.png)

## Documentation

- **Search** (Japanese) · [String matching](docs/index.md#文字列の照合) · [Lists and dictionaries](docs/index.md#一時的な検索) · [Search modes](docs/index.md#検索モード) · [Ranking](docs/index.md#順位と検索理由)
- **Indexing** (Japanese) · [Storage and bulk updates](docs/index.md#保存と一括更新) · [Filters](docs/index.md#絞り込みと検索結果) · [Facets and pagination](docs/index.md#集計とページ送り)
- **Text processing** (Japanese) · [Japanese analysis](docs/index.md#日本語の解析) · [Term extraction and replacement](docs/index.md#辞書による抽出と置換) · [Duplicate detection](docs/index.md#重複候補の検出)
- **DuckDB** · [Python client, CLI and HTTP API](docs/duckdb.md)

## License

Roughsearch uses the [MIT License](LICENSE). [Sudachi](https://github.com/WorksApplications/Sudachi) is licensed under Apache 2.0.
