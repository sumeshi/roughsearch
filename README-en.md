# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch" width="340">

[日本語](README.md)

Roughsearch is a Python library for searching text in Japanese or English. You can search lists and documents without running a search server.

Here are three phrases from Kenji Miyazawa’s [ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html), split at the commas.

```python
import roughsearch as rs

phrases = [
    "あのイーハトーヴォのすきとおった風",
    "夏でも底に冷たさをもつ青いそら",
    "うつくしい森で飾られたモリーオ市",
]

print(rs.rank("いーは", phrases))
# ['あのイーハトーヴォのすきとおった風']

print(rs.rank("iihato", phrases))
# ['あのイーハトーヴォのすきとおった風']

print(rs.rank("森", phrases))
# ['うつくしい森で飾られたモリーオ市']
```

`rank()` returns matching items in order of relevance. If you are unsure how to spell イーハトーヴォ, type the beginning of its reading in hiragana or romaji.

## Installation

The examples use Python 3.11 or later and the Roughsearch development build (0.2.0a4).

Sign in to GitHub and open a successful [development build](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop). Under **Artifacts**, download the `packages-*` archive for your operating system. Extract it and run this command in the extracted folder.

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a4"
```

The `[core]` extra installs the standard Japanese dictionary. Choose `[small]` to save space or `[full]` for broader coverage of names and places.

Rebuild indexes created with 0.2.0a3 or earlier from the original documents in a new directory.

## Usage

| Task | Call | Result |
| --- | --- | --- |
| Check a string | `rs.match(query, text)` | `True` / `False` |
| Rank items in a list | `rs.rank(query, items)` | Original matching items in relevance order |
| Search titles and bodies together | `rs.search(query, books)` | Matching articles |
| Search an existing collection | `index.search(query)` | Hits with IDs, scores and snippets |

### Match and highlight text

A match on a reading highlights the corresponding characters in the original text.

```python
import roughsearch as rs

text = "あのイーハトーヴォのすきとおった風"
print(rs.match("いーは", text))      # True
print(rs.highlight("いーは", text))  # あの<mark>イーハトーヴォ</mark>のすきとおった風
```

### Search by title or text

Use `key` with `rank()` to search only the title. By default `search()` searches both `title` and `body`. Both functions return the original dictionaries, including the IDs.

```python
import roughsearch as rs

books = [
    {"id": 1, "title": "ポラーノの広場", "body": "あのイーハトーヴォのすきとおった風"},
    {"id": 2, "title": "吾輩は猫である", "body": "吾輩は猫である。名前はまだ無い。"},
]

for book in rs.rank("ポラーノ", books, key=lambda b: b["title"]):
    print(book["id"], book["title"])
# 1 ポラーノの広場

for book in rs.search("名前", books):
    print(book["id"], book["title"])
# 2 吾輩は猫である
```

Pass `fields=["name", "description"]` if your keys differ. Use `limit=5` to get only the top five matches.

### Refine a search

By default, a space separates required terms. The last term can be incomplete. Put `-` before a term to exclude it.

| Query | Option | Matching titles in the example above |
| --- | --- | --- |
| `いーは` | Default | ポラーノの広場 |
| `ポラーノ 風` | Default | ポラーノの広場 |
| `風 -猫` | Default | ポラーノの広場 |
| `風 猫` | `mode="any"` | Both |
| `イーハトーヴォ 風` | `mode="all"` | ポラーノの広場 |
| `イーハトーヴォ 風` | `mode="phrase"` | Neither (のすきとおった separates the words) |

Use `mode="all"` for whole terms, `mode="phrase"` for adjacent terms in order, or `mode="natural"` to search by keywords from a question.

Use `fuzzy=True` to allow typos.

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## Search long documents

Use an `Index` for repeated searches. Here we put the three phrases on separate lines so each result can point back to its source.

```python
from roughsearch import Index

text = """あのイーハトーヴォのすきとおった風、
夏でも底に冷たさをもつ青いそら、
うつくしい森で飾られたモリーオ市"""

with Index() as index:
    index.add_text("ポラーノの広場", text, split="line")

    print(index.suggest("もりーお"))
    # ['モリーオ']

    hit = index.search("森 モリーオ", mode="auto", limit=1)[0]
    print(hit.path, hit.line_start, hit.content)
    # ポラーノの広場 3 うつくしい森で飾られたモリーオ市

    print(hit.snippet)
    # うつくしい<mark>森</mark>で飾られた<mark>モリーオ</mark>市

    print(index.context(hit, before=1, after=0)[0].strip())
    # 夏でも底に冷たさをもつ青いそら、
```

Use `hit.content` for plain text and `hit.snippet` for highlighted HTML. `context()` also retrieves neighboring passages.

### Search the full book

Run this command from the repository root to download *ポラーノの広場* directly from Aozora Bunko and search the full text for いーは.

```sh
python demo/aozora.py --query いーは --save polano.txt
```

Omit `--save polano.txt` to avoid saving the text. To reuse the file, call `index.add_file("polano.txt", split="sentence")`. Line numbers refer to the saved text after removing ruby and editorial notes.

### Select passages for an AI assistant

`mode="auto"` starts with phrase matches. If needed, it expands the search to prefixes, likely typos and keywords from the question. If 猫 is the only completion for ねこ, a passage containing 山猫 can also appear further down the results.

- `max_chars=4000` caps the total length of the returned plain text at 4,000 characters.
- `diversify=True` removes near duplicates and prioritizes results from different files.
- `Index("books.index")` keeps the index between runs. Adding a file again replaces its previous passages.

### Filter and count results by author

Use `filters` to limit results to one author and `facets` to count matches for each author.

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many([
        (1, "ポラーノの広場", "あのイーハトーヴォのすきとおった風", {"author": "宮沢賢治"}),
        (2, "吾輩は猫である", "吾輩は猫である。名前はまだ無い。", {"author": "夏目漱石"}),
    ])

    print(index.search_ids("風 猫", mode="any", filters={"author": "宮沢賢治"}))
    # [1]

    page = index.search_page("風 猫", mode="any", facets=["author"])
    print(page.total, sorted(page.facets["author"].items()))
    # 2 [('夏目漱石', 1), ('宮沢賢治', 1)]
```

Each row contains an ID, title, body and metadata. Reuse an ID to replace the record or call `index.delete(2)` to remove it. To fetch the next page, pass `cursor=page.next_cursor` with the same search options until the cursor is `None`.

## Japanese text analysis

You can also extract nouns and readings independently of search.

```python
import roughsearch as rs

text = "あのイーハトーヴォのすきとおった風"
print(rs.nouns(text))      # ['イーハトーヴォ', '風']
print(rs.reading("風"))    # カゼ
print(rs.romaji("風"))     # kaze
```

Use `rs.tokenize(text)` for a list of words or `rs.analyze(text)` for parts of speech, dictionary forms, readings and offsets.

## Try it in your browser

Search your own text and 100 passages from Japanese fiction in Aozora Bunko without installing Python. The demo colors individual words and shows stronger matches in darker shades.

Sign in to GitHub and open a successful [browser build](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop). Download `roughsearch-offline` from **Artifacts**, extract it and open `roughsearch-playground.html`.

[<img src="docs/token-search.png" alt="Highlights for 青 and 青い and matching passages" width="560">](docs/token-search.png)

## Performance

We indexed short synthetic documents and searched for 認証, retrieving the top ten results with snippets. Search times are medians of 30 runs after one warm-up query.

| Documents | Indexing time | Search time | Peak memory |
| ---: | ---: | ---: | ---: |
| 10,000 | 0.89 s | 0.37 ms | 143 MiB |
| 100,000 | 10.44 s | 1.19 ms | 151 MiB |

[Measured](benchmarks/measure.py) on Linux with 4 vCPUs, Python 3.13 and the Core dictionary. Peak memory is the sampled RSS of the entire process. Results vary with document length and query.

## License

Roughsearch uses the [MIT License](LICENSE). [Sudachi](https://github.com/WorksApplications/Sudachi) is licensed under Apache 2.0.
