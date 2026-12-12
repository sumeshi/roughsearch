# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

[日本語](README-ja.md)

Roughsearch is a Python library for searching Japanese and English text in the same index. The Rust extension uses Tantivy and Sudachi.rs. Searches run in the Python process.

## Python quick start

To build the `develop` branch from this checkout, use Python 3.11+, Rust 1.91+ and [uv](https://docs.astral.sh/uv/).

```sh
uv run --locked --no-dev python
```

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "認証を設定", title="OAuth認証")
    index.add(2, "認証の手順")
    index.add(3, "申請の承認")
    assert index.search_ids("oauth にんしょ") == [1]
    assert index.search_ids("oauth nin") == [1]
    assert index.search_ids("認") == [1, 2, 3]
```

The final word can match a prefix, including a kana or romaji reading. For `認`, the prefix in `認証` ranks above the substring in `承認`. Document 1 ranks first because it matches in both the title and the body.

`Index()` stores documents in memory. Use `Index("articles.index")` to save them in a directory. Writes are searchable immediately. `search_ids()` returns IDs in rank order. `search()` also returns scores, titles and highlighted snippets.

See the [Index guide (Japanese)](docs/index.md) for scoring, bulk updates and persistence.

## DuckDB client, CLI and HTTP API

The remaining examples use the optional `roughsearch[duckdb]` package extra. From this checkout, run the following command and activate the project's virtual environment.

```sh
uv sync --locked --no-dev --extra duckdb
```

The DuckDB client stores documents in a single `.duckdb` file and uses BM25. It has its own index format and requires an explicit rebuild after writes.

### Embedded DuckDB client

```python
import roughsearch

with roughsearch.Client("docs.duckdb", language="ja") as rs:
    rs.add("doc-001", title="いろはにほへと", body="あのイーハトーヴォのすきとおった風")
    rs.add("doc-002", title="ちりぬるを", body="夏でも底に冷たさをもつ青いそら")
    rs.reindex()

    results = rs.search("風")
    for hit in results.hits:
        print(hit.score, hit.title, hit.snippet)
```

### CLI Server
The server exposes a REST API that any frontend can use for search.

```bash
$ roughsearch init docs.duckdb --language ja
$ roughsearch add docs.duckdb ./docs
$ roughsearch serve docs.duckdb --port 8080
```

`add`, `serve`, `search`, and `dump` normally use the default language saved by `init`. If needed, you can temporarily override it with `--language`.

### HTTP Client
When you want to connect to a running Roughsearch server and query it.

```python
import roughsearch

rs = roughsearch.HttpClient("http://localhost:8080")
rs.add("doc-001", title="Sky", body="blue sky", reindex=True)
docs = rs.list_documents(limit=10)
rs.update_document("doc-001", title="Sky v2", body="clear blue sky", reindex=True)
results = rs.search("空")
```


## CLI Reference

### Commands

| Command | Description |
| --- | --- |
| `init <db_path>` | Initialize and create a new database |
| `add <db_path> <path>` | Add documents from a directory and rebuild the index |
| `serve <db_path>` | Start the REST API server |
| `search <db_path> <query>` | Search from the command line |
| `reindex <db_path>` | Rebuild the FTS index, for example after adding documents |
| `reanalyze <db_path>` | Reanalyze stored documents with the current analyzer and rebuild the index, for example after a software update |
| `dump <db_path>` | Print stored documents as JSON to stdout |
| `stats <db_path>` | Show the document count |
| `inspect [text]` | Analyzer debugging command that prints tokenization results as JSON |

### Options

#### init

| Option | Default | Description |
| --- | --- | --- |
| `--language` | `ja` | Database analyzer language (`en` or `ja`) |

#### add

| Option | Default | Description |
| --- | --- | --- |
| `--glob` | `None` | Glob pattern for target files such as `*.md` |
| `--language` | `None` | Temporarily override the language for added documents |

#### serve

| Option | Default | Description |
| --- | --- | --- |
| `--language` | `None` | Temporarily override the default language used by the server |
| `--host` | `127.0.0.1` | Bind address |
| `--port` | `8080` | Port number |

#### search

| Option | Default | Description |
| --- | --- | --- |
| `--language` | `None` | Language filter for the search |
| `--limit` | `20` | Maximum number of results |

#### dump

| Option | Default | Description |
| --- | --- | --- |
| `--language` | `None` | Filter by language |
| `--limit` | `20` | Maximum number of output rows |

#### inspect

| Option | Default | Description |
| --- | --- | --- |
| `--language` | `ja` | Analyzer language |
| `--title` | `""` | Text to analyze on the title side |
| `--file` | `None` | Read the body from a file. If set, it takes precedence over the positional `text` argument |


## Examples

### Index and Search a Local Document Directory

```bash
$ roughsearch init notes.duckdb --language ja
$ roughsearch add notes.duckdb ./notes --glob "*.md"
$ roughsearch search notes.duckdb "ニンジャ"
```

### Embedded Python Use with Metadata and Filters

```python
import roughsearch

with roughsearch.Client("notes.duckdb", language="ja") as rs:
    rs.add(
        "note-001",
        title="いろはにほへと",
        body="あのイーハトーヴォのすきとおった風",
        metadata={"tags": ["note", "japanese"], "source": "handbook"},
        source_uri="handbook/note-001.md",
    )
    rs.reindex()

    from roughsearch.search.query import SearchQuery, SearchFilters
    results = rs.search(
        SearchQuery(
            query="風",
            filters=SearchFilters(tags=["note"]),
            highlight=True,
            limit=10,
        )
    )
```

### Start the API Server and Search with curl

```bash
$ roughsearch serve docs.duckdb --port 8080 &

$ curl -s -X POST "http://localhost:8080/documents?reindex=true" \
  -H "Content-Type: application/json" \
  -d '{"id":"1","title":"いろはにほへと","body":"あのイーハトーヴォのすきとおった風"}'

$ curl -s -X POST http://localhost:8080/search \
  -H "Content-Type: application/json" \
  -d '{"query":"風","limit":5}' | python -m json.tool

$ curl -s http://localhost:8080/documents?limit=10 | python -m json.tool
```

### Bulk Add

```python
import roughsearch

docs = [
    {"id": "1", "title": "いろはにほへと", "body": "あのイーハトーヴォのすきとおった風"},
    {"id": "2", "title": "ちりぬるを",  "body": "夏でも底に冷たさをもつ青いそら"},
]

with roughsearch.Client("bulk.duckdb") as rs:
    rs.add_documents(docs)
    rs.reindex()
    print(rs.search("風").total)
```

---

## Output Format

```json
{
  "query": "風",
  "total": 1,
  "hits": [
    {
      "id": "doc-001",
      "score": 8.512,
      "title": "いろはにほへと",
      "snippet": "あのイーハトーヴォのすきとおった<mark>風</mark>",
      "body": "あのイーハトーヴォのすきとおった風",
      "language": "ja",
      "source_uri": null,
      "heading_path": null,
      "parent_id": null,
      "chunk_id": null,
      "metadata": {}
    }
  ]
}
```

## REST API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `GET` | `/stats` | Document counts by language |
| `POST` | `/documents` | Add one document |
| `POST` | `/documents/bulk` | Add multiple documents |
| `GET` | `/documents` | List documents |
| `GET` | `/documents/{id}` | Fetch a document by ID |
| `PUT` | `/documents/{id}` | Update an existing document |
| `DELETE` | `/documents/{id}` | Soft-delete a document |
| `POST` | `/purge` | Physically delete soft-deleted documents |
| `POST` | `/search` | Full-text search |
| `POST` | `/reindex` | Rebuild the FTS index |
| `POST` | `/optimize` | Run a DB checkpoint and compaction |


## DuckDB notes

* **Reindexing is required after writes unless you opt in per request.** Embedded `Client.add()` and `Client.add_documents()` still need `reindex()` by default. Over HTTP, `POST /documents`, `POST /documents/bulk`, and `PUT /documents/{id}` accept `?reindex=true` if you want the write reflected in search immediately.
* **Assume a single writer.** DuckDB does not support concurrent writes. Run one server process and only one write operation at a time.
* **It listens on localhost by default.** If you need external access, place it behind a reverse proxy such as nginx.


## License
MIT. See [LICENSE](LICENSE) for details.

powered by [Sudachi](https://github.com/WorksApplications/Sudachi): Apache License v2.0
