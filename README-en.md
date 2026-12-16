# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch" width="340">

[日本語](README.md)

Roughsearch is a Python library for searching text in Japanese or English. You can search lists and documents without running a search server.

Pass a query and a list to `rank()` to get the matching items in order of relevance.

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

The query 認 ranks 認証 above 承認 because the character occurs at the start of the word. You can also type the beginning of a Japanese reading in kana or romaji.

You can offer completions as users type, show matching passages from articles, or extract nouns from Japanese text.

## Installation

The examples use Python 3.11 or later and the Roughsearch development build (0.2.0a3).

Sign in to GitHub and open a successful [development build](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop). Under **Artifacts**, download the `packages-*` archive for your operating system. Extract it and run this command in the extracted folder.

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

The `[core]` extra installs the standard Japanese dictionary. Choose `[small]` to save space or `[full]` for broader coverage of names and places.

## Usage

| Task | Call | Result |
| --- | --- | --- |
| Check a string | `rs.match(query, text)` | `True` / `False` |
| Rank items in a list | `rs.rank(query, items)` | Original matching items in relevance order |
| Search titles and bodies together | `rs.search(query, articles)` | Matching articles |
| Search an existing collection | `index.search(query)` | Hits with IDs, scores and snippets |

### Match and highlight text

A match on a reading highlights the corresponding characters in the original text.

```python
import roughsearch as rs

text = "二段階認証の設定"
print(rs.match("にんしょ", text))      # True
print(rs.highlight("にんしょ", text))  # 二段階<mark>認証</mark>の設定
```

### Find articles in a list

Pass a function to `rank()` as `key` to select the text to search. The results retain the original article IDs and bodies.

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

再送 appears only in the body of the second article. By default, `rs.search()` checks both `title` and `body`. If your records use other keys, pass `fields=["name", "description"]`.

For the top five matches, use `rs.search("認証", articles, limit=5)`. You can also pass `limit` to `rank()`.

### Refine a search

By default, a space separates required terms. The last term can be incomplete. Put `-` before a term to exclude it.

| Query | Option | Matching titles in the example above |
| --- | --- | --- |
| `にんしょ` | Default | Both |
| `認証 コード` | Default | 認証コードが届かない |
| `認証 -コード` | Default | 二段階認証の設定 |
| `設定 コード` | `mode="any"` | Both (either term) |
| `認証 設定` | `mode="all"` | 二段階認証の設定 |
| `認証 設定` | `mode="phrase"` | Neither (の separates the two words) |

Use `mode="all"` for whole terms, `mode="phrase"` for adjacent terms in order, or `mode="natural"` to search by keywords from a question.

Use `fuzzy=True` to allow typos.

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## Build an article search

If you search the same articles on each keystroke, add them to an `Index` once.

### Show suggestions and highlighted snippets

Call `suggest()` as the user types. Use `search()` to display each matching title with a highlighted excerpt from the body.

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

### Save articles and filter by category

An in-memory `Index()` lasts until you close it. To keep your articles between runs, pass a directory and reopen it the next time you search.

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

Each tuple contains an ID, title, body and metadata. Reuse an ID to replace the entire article. To remove an article, call `index.delete(2)` with its ID.

Use `facets` for counts beside each category. To fetch the next page, repeat the same query and options with `cursor=page.next_cursor`. The last page has a `next_cursor` of `None`.

## Japanese text analysis

You can analyze Japanese text on its own. For example, keep 東京都 as a single noun or split it into 東京 and 都.

```python
import roughsearch as rs

text = "東京都で検索エンジンを作った。"
print(rs.nouns(text))            # ['東京都', '検索エンジン']
print(rs.nouns(text, mode="A"))  # ['東京', '都', '検索', 'エンジン']
print(rs.reading("東京都"))      # トウキョウト
print(rs.romaji("認証"))         # ninshou
```

Use `rs.tokenize(text)` to include particles and punctuation. Use `rs.analyze(text)` for each word’s part of speech, dictionary form, reading and position in the text.

## Try it in your browser

Search your own text and 100 passages from Japanese fiction in Aozora Bunko without installing Python. The demo colors individual words and shows stronger matches in darker shades.

Sign in to GitHub and open a successful [browser build](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop). Download `roughsearch-offline` from **Artifacts**, extract it and open `roughsearch-playground.html`.

[<img src="docs/token-search.png" alt="Highlights for 青 and 青い and matching passages" width="560">](docs/token-search.png)

## Performance

We indexed short synthetic documents and searched for 認証, retrieving the top ten results with snippets. Search times are medians of 30 runs after one warm-up query.

| Documents | Indexing time | Search time | Peak memory |
| ---: | ---: | ---: | ---: |
| 10,000 | 1.11 s | 0.43 ms | 141 MiB |
| 100,000 | 9.68 s | 1.31 ms | 151 MiB |

[Measured](benchmarks/measure.py) on Linux with 4 vCPUs, Python 3.13 and the Core dictionary. Peak memory is the sampled RSS of the entire process. Results vary with document length and query.

## License

Roughsearch uses the [MIT License](LICENSE). [Sudachi](https://github.com/WorksApplications/Sudachi) is licensed under Apache 2.0.
