# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

[日本語](README.md) · [Python API (Japanese)](docs/index.md) · [DuckDB and CLI](docs/duckdb.md)

Roughsearch is a Python library for searching Japanese and English text in the same index. A Rust extension runs Tantivy and Sudachi.rs in the Python process.

[Browser builds](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop) · [Demo instructions](demo/README.md) · [Token visualization](docs/tokens.png) · [Search results](docs/playground.png)

## Install a development wheel

Sign in to GitHub and download the `packages-*` artifact for your OS from a successful [wheel build](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop). Unzip it and run the following command there with Python 3.11 or later. The wheel includes the native extension.

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a3"
```

Use `[small]` for a smaller dictionary or `[full]` for more proper names. Each extra installs only the selected dictionary. Omit the extra if you already have a supported Sudachi dictionary.

## Match one string at a time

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

Use `rs.match()` for one string or `rs.compile()` to reuse a query across many strings. The matcher provides `score(text)` for the whole string and `matches(text)` for the offsets, kind and score of each match. These calls require no index.

## Analyze text and search Python objects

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

`rs.analyze(text)` returns surfaces, dictionary forms, normalized terms, parts of speech, readings and character offsets.

`rs.rank()` scores each item directly and returns the original matching objects in score order. Pass a `key` function to select the text to score. Use `rs.search()` to build a temporary index that accounts for document frequency and title weights.

## Extract terms and standardize spelling

```python
import roughsearch as rs

text = "パイソンとRustを使ってPythonのライブラリを作る"
terms = {"Python": ["パイソン"], "Rust": ["ラスト"]}
assert rs.extract(text, terms) == ["Python", "Rust"]

spellings = {"パイソン": "Python", "github": "GitHub"}
assert rs.replace("パイソンとＧｉｔＨｕｂ", spellings, variants=True) == "PythonとGitHub"
```

`rs.extract()` resolves aliases and returns each canonical name once, in order of first appearance. Use `rs.Extractor(terms).matches(text)` for individual occurrences and offsets. Replacement respects token boundaries and processes each match once.

## Find potential duplicates

```python
import roughsearch as rs

names = ["株式会社山田商店", "山田商店（株）", "ヤマダ商店"]
for pair in rs.duplicates(names):
    print(pair.left, pair.right, pair.reason, pair.score)
```

Japanese company prefixes and suffixes, readings and token similarity help identify pairs for review. The original records stay unchanged.

## Reuse an index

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

`Index()` lives in memory. Use `Index("articles.index")` to save documents to a directory. Writes are searchable immediately.

The final word can match a prefix, including a kana or romaji reading. For `認`, the prefix in `認証` ranks above the substring in `承認`. Document 1 earns an additional score for matching in both the title and the body.

| Use case | API |
|---|---|
| Complete a reading | `index.suggest("にんしょ")` |
| Count documents containing related terms | `index.cooccurrences("認証")` |
| Match all or any terms | `mode="all"` or `mode="any"` |
| Extract and rank keywords from a question | `mode="natural"` |
| Match adjacent tokens in order | `mode="phrase"` |
| Allow a typo | `index.search("pyhton", fuzzy=True)` |
| Find related documents | `index.similar(1)` |
| Match a reading across word boundaries | `index.search("にんしょうとーくん")` |
| Locate matches in the original text | `hit.matches[0].start`, `hit.matches[0].end` |
| Apply a database delta | `index.sync(documents, deleted_ids=[3])` |
| Inspect why a result matched | `index.explain("認証", 1)` |

## Filter by price and count matching products by brand

```python
import roughsearch as rs

with rs.Index(weights={"title": 2.0}) as index:
    index.add(1, "For commuting", title="Wireless earbuds", metadata={"brand": "A", "price": 89})
    index.add(2, "For running", title="Wireless earbuds", metadata={"brand": "B", "price": 125})
    page = index.search_page(
        "wireless earbuds", filters={"price": {"lte": 100}}, facets=["brand"]
    )
    assert page.total == 1 and page.facets["brand"] == {"A": 1}
```

Use `group_by` to keep one hit per article and pass `page.next_cursor` as `cursor` to fetch the next page.

## Try the development version

Roughsearch requires Python 3.11+. To build the `develop` branch from this checkout, install Rust 1.91+ and [uv](https://docs.astral.sh/uv/), then run the following command.

```sh
uv run --locked --no-dev python
```

Download `roughsearch-offline` from a successful [browser build](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop) and open the extracted `roughsearch-playground.html`.

The [playground](demo/README.md) searches the text in the editor and 100 passages from ten Japanese works of fiction in Aozora Bunko with one query. Select [青](docs/token-search.png) to see two matches in Kenji Miyazawa’s *ポラーノの広場* and ten ranked passages below. Filter by author or follow a work’s title to its source. Stronger matches appear darker. Paste your own text or open a result in the editor to compare Sudachi modes A, B and C or color words by part of speech.

The WebAssembly build runs the tokenizer and direct matcher in a browser worker. The local Python version uses the same tokenizer and a Tantivy index. Run it with `uv run --locked --no-dev python demo/server.py` and open [http://127.0.0.1:8765](http://127.0.0.1:8765).

By default, Roughsearch selects the first installed dictionary in the order Core, Small, Full. Pass `dictionary="small"`, `"core"` or `"full"` to select one explicitly. A CSV file or compiled Sudachi user dictionary can be supplied with `user_dict=`. Version 0.2.0a3 stores tokens and offsets for highlighting and co-occurrence counts. Rebuild older indexes from their source documents in a new directory.

See the [Python API guide (Japanese)](docs/index.md) for ranking, filters, bulk writes and concurrent readers. The [DuckDB client, CLI and HTTP API](docs/duckdb.md) are available with the `duckdb` extra.

## License

[MIT](LICENSE). [Sudachi](https://github.com/WorksApplications/Sudachi) is licensed under Apache 2.0.
