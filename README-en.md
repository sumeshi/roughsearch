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

Use `fuzzy=True` to allow typos.

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## Installation

The examples use Python 3.11 or later and the Roughsearch development build (0.2.0a3).

Sign in to GitHub and open a successful [development build](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop). Under **Artifacts**, download the `packages-*` archive for your operating system. Extract it and run this command in the extracted folder.

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

## Search a list of articles

Use `key` to choose which field to search. Each result is the original dictionary, so you still have the article ID.

```python
import roughsearch as rs

articles = [
    {"id": 1, "title": "二段階認証の設定"},
    {"id": 2, "title": "パスワードの変更"},
]

print(rs.rank("にんしょう", articles, key=lambda article: article["title"]))
# [{'id': 1, 'title': '二段階認証の設定'}]
```

## Show suggestions and highlight matches

For repeated searches, add your articles to an `Index` once. Use `suggest()` for completions as you type and `search()` for highlighted snippets.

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

To keep the documents between runs, specify a directory with `Index("articles.index")`.

## Extract nouns from Japanese text

```python
import roughsearch as rs

text = "東京で電車に乗る。"
print(rs.nouns(text))     # ['東京', '電車']
print(rs.tokenize(text))  # ['東京', 'で', '電車', 'に', '乗る', '。']
print(rs.reading("東京"))  # トウキョウ
```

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
