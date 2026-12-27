# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch" width="340">

[日本語](README.md)

Roughsearch is a Python library for searching text in Japanese or English. You can search lists and documents without running a search server.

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

The development version (0.2.0a4) requires Python 3.14 or later, Rust 1.91 or later, and Git.

```sh
python -m pip install "roughsearch[core] @ git+https://github.com/sumeshi/roughsearch.git@develop"
```

The `[core]` extra installs the standard Japanese dictionary. Choose `[small]` to save space or `[full]` for broader coverage of names and places.

Rebuild indexes created with older dictionaries from the original documents in a new directory. Recompile any user dictionaries (`.dic`) with Sudachi 0.7.0 and the same system dictionary you use for search.

## Usage

| Task | Call | Result |
| --- | --- | --- |
| Check a string | `rs.match(query, text)` | `True` / `False` |
| Rank items in a list | `rs.rank(query, items)` | Original matching items in relevance order |
| Search titles and bodies together | `rs.search(query, docs)` | Matching documents |
| Search an existing collection | `index.search(query)` | Hits with IDs, scores and snippets |
| [Stream all matches](docs/index.md#検索結果を順に読み出す) | `index.scan(query)` / `index.scan_ids(query)` | Iterator over matching hits or IDs |
| [Search as you type](docs/index.md#入力中の検索) | `index.search_stream(queries)` | Async iterator yielding the latest query and its hits |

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

docs = [
    {"id": 1, "title": "夏の風景", "body": "あのイーハトーヴォのすきとおった風"},
    {"id": 2, "title": "猫の紹介", "body": "名前はまだ無い。"},
]

for doc in rs.rank("夏", docs, key=lambda doc: doc["title"]):
    print(doc["id"], doc["title"])
# 1 夏の風景

for doc in rs.search("名前", docs):
    print(doc["id"], doc["title"])
# 2 猫の紹介
```

Pass `fields=["name", "description"]` if your keys differ. Use `limit=5` to get only the top five matches.

### Refine a search

By default, a space separates required terms. The last term can be incomplete. Put `-` before a term to exclude it.

| Query | Option | Matching titles in the example above |
| --- | --- | --- |
| `いーは` | Default | 夏の風景 |
| `夏 風` | Default | 夏の風景 |
| `風 -猫` | Default | 夏の風景 |
| `風 猫` | `mode="any"` | Both |
| `イーハトーヴォ 風` | `mode="all"` | 夏の風景 |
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
    index.add_text("sample.txt", text, split="line")

    print(index.suggest("もりーお"))
    # ['モリーオ']

    hit = index.search("森 モリーオ", mode="auto", limit=1)[0]
    print(hit.path, hit.line_start, hit.content)
    # sample.txt 3 うつくしい森で飾られたモリーオ市

    print(hit.snippet)
    # うつくしい<mark>森</mark>で飾られた<mark>モリーオ</mark>市

    print(index.context(hit, before=1, after=0)[0].strip())
    # 夏でも底に冷たさをもつ青いそら、
```

Use `hit.content` for plain text and `hit.snippet` for highlighted HTML. `context()` also retrieves neighboring passages.

Use `index.add_file("sample.txt", split="sentence")` to index a file one sentence at a time. [Download a sample][sample]

### Select passages for an AI assistant

`mode="auto"` starts with phrase matches. If needed, it expands the search to prefixes, likely typos and keywords from the question. If 猫 is the only completion for ねこ, a passage containing 山猫 can also appear further down the results.

- `max_chars=4000` caps the total length of the returned plain text at 4,000 characters.
- `diversify=True` removes near duplicates and prioritizes results from different files.
- `Index("docs.index")` keeps the index between runs. Adding a file again replaces its previous passages.

### Filter and count results by category

Use `filters` to limit results to one category and `facets` to count matches for each category.

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many([
        (1, "夏の風景", "あのイーハトーヴォのすきとおった風", {"category": "自然"}),
        (2, "猫の紹介", "名前はまだ無い。", {"category": "動物"}),
    ])

    print(index.search_ids("風 猫", mode="any", filters={"category": "自然"}))
    # [1]

    page = index.search_page("風 猫", mode="any", facets=["category"])
    print(page.total, sorted(page.facets["category"].items()))
    # 2 [('動物', 1), ('自然', 1)]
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

Search your own text and 100 sample documents without installing Python. The demo colors individual words and shows stronger matches in darker shades.

Sign in to GitHub and open a successful [browser build](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop). Download `roughsearch-offline` from **Artifacts**, extract it and open `roughsearch-playground.html`.

[<img src="docs/token-search.png" alt="Highlights for 青 and 青い and matching passages" width="560">](docs/token-search.png)

## Performance

We indexed short synthetic documents and searched for 認証, retrieving the top ten results with snippets. Search times are medians of 30 runs after one warm-up query.

| Documents | Indexing time | Search time | Peak memory |
| ---: | ---: | ---: | ---: |
| 10,000 | 0.81 s | 0.29 ms | 153 MiB |
| 100,000 | 11.25 s | 1.11 ms | 166 MiB |

[Measured](benchmarks/measure.py) on Linux with 4 vCPUs, Python 3.15.2 and the Core dictionary. Peak memory is the sampled RSS of the entire process. Results vary with document length and query.

## License

Roughsearch uses the [MIT License](LICENSE). [Sudachi](https://github.com/WorksApplications/Sudachi) is licensed under Apache 2.0.

The examples use excerpts from Kenji Miyazawa’s [ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html) and Natsume Sōseki’s [吾輩は猫である](https://www.aozora.gr.jp/cards/000148/card789.html), both from [Aozora Bunko](https://www.aozora.gr.jp/). [Sources and contributor credits for all 10 demo texts](demo/books.json)

[sample]: demo/README.md#青空文庫の原文で検索する
