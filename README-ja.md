# Roughsearch

![roughsearch-logo](https://gist.githubusercontent.com/sumeshi/c2f430d352ae763273faadf9616a29e5/raw/1b6cc5ab252d12d762f1911717a46be846fc0756/roughsearch.svg)

**なるべく考えなくていい全文検索エンジン。**

Roughsearch は、DuckDB と BM25 を基盤とした軽量な全文検索エンジンです。日本語と英語のみを対象としています。CLIから使ってもいいし、Pythonから呼び出して使うこともできます。

さて、フォルダに置かれた大量のテキストをいい感じに検索したいとき、あなたはどうしますか？
まずは Dockerfile を作って？ Elasticsearch コンテナを立ち上げる？形態素解析機プラグインを入れて？大量の API リクエストを送り込む？無限に長い時間をかけてインデックスさせる？いいえ、一生が終わってしまいます。

Roughsearch は一切の柔軟性を捨て去っています。きめ細かな設定も、荘厳なスコアリングも、何もかもができません。このソフトウェアのただ一つの目的は、 **「雑に検索する」** です。`$ pip install roughsearch` で環境がすべて整う。対象フォルダを読み込むようコマンドを叩けばインデックスがすべて終わり。それだけ。


## アーキテクチャ
Roughsearch は、読み込んだドキュメントに以下の処理を施してインデックスします。

1. テキストを読んで、 [Sudachi](https://github.com/WorksApplications/Sudachi) によって形態素解析を行います。
2. 分解した形態素から、主要語抽出（名詞・動詞・形容詞中心）を行います。
3. 抽出した語句の正規化形と、それをローマ字に変換した語句をインデックスします。

検索時には、**元の語句を高スコア**、**変換されたアルファベットを低スコア**として扱い、**重み付きスコアリング**によるベストマッチを行います。また、これらの情報は1つの `.duckdb` に保存されるため、高い可搬性を誇ります。


## インストール

```bash
$ pip install roughsearch
```

このソフトウェアの動作には、Python 3.11 以上が必要です。


## 使い方

### 組み込み利用
あなたの作っているシステムに簡易全文検索エンジンをつけたいときに。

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

### CLI サーバ
とりあえず動かしたいときに。  
サーバは REST API を公開します。任意のフロントエンドから検索に利用できます。

```bash
$ roughsearch init docs.duckdb --language ja
$ roughsearch add docs.duckdb ./docs
$ roughsearch serve docs.duckdb --port 8080
```

`add` / `serve` / `search` / `dump` は、通常は `init` 時に保存したデフォルト言語を使います。必要なら `--language` で一時的に上書きできます。

### HTTP クライアント
起動中の Roughsearch サーバに接続して検索したいときに。

```python
import roughsearch

rs = roughsearch.HttpClient("http://localhost:8080")
rs.add("doc-001", title="空", body="青い空", reindex=True)
docs = rs.list_documents(limit=10)
rs.update_document("doc-001", title="空 v2", body="澄んだ青い空", reindex=True)
results = rs.search("空")
```


## CLI リファレンス

### コマンド

| コマンド                       | 説明 |
| -------------------------- | ----------------------------- |
| `init <db_path>`           | 新しいデータベースを初期化して作成 |
| `add <db_path> <path>`     | ディレクトリ内のドキュメントを追加し、インデックスを再構築 |
| `serve <db_path>`          | REST API サーバを起動 |
| `search <db_path> <query>` | コマンドラインから検索 |
| `reindex <db_path>`        | FTS インデックスを再構築 (文書追加への追従など) |
| `reanalyze <db_path>`      | 保存済み文書を現在の analyzer で再解析、再インデックス化 (ソフトウェアアップデートへの追従など) |
| `dump <db_path>`           | 保存済みドキュメントの一覧を JSON で標準出力 |
| `stats <db_path>`          | ドキュメント数を表示 |
| `inspect [text]`           | Analyzer デバッグ機能。トークナイザーの結果を JSON で標準出力 |

### オプション

#### init

| オプション        | デフォルト | 説明                                |
| ------------ | ----- | --------------------------------- |
| `--language` | `ja`  | DB の analyzer 言語設定（en \| ja） |

#### add

| オプション        | デフォルト      | 説明                |
| ------------ | ---------- | ----------------- |
| `--glob`     | `None`     | 対象ファイルのglobパターン (*.md など)      |
| `--language` | `None`     | 追加するドキュメントの言語を一時的に上書き |

#### serve

| オプション        | デフォルト       | 説明          |
| ------------ | ----------- | ----------- |
| `--language` | `None`      | サーバ起動時の既定言語を一時的に上書き |
| `--host`     | `127.0.0.1` | バインドアドレス    |
| `--port`     | `8080`      | ポート番号       |

#### search

| オプション        | デフォルト      | 説明     |
| ------------ | ---------- | ------ |
| `--language` | `None`     | 検索時の言語フィルタ |
| `--limit`    | `20`       | 最大出力件数  |

#### dump

| オプション        | デフォルト      | 説明         |
| ------------ | ---------- | ---------- |
| `--language` | `None`     | 言語で絞り込み    |
| `--limit`    | `20`       | 最大出力件数     |

#### inspect

| オプション        | デフォルト | 説明                                  |
| ------------ | ----- | ----------------------------------- |
| `--language` | `ja`  | analyzer の言語設定                          |
| `--title`    | `""`  | title 側の解析対象テキスト                     |
| `--file`     | `None`| 本文をファイルから読む。指定時は位置引数 `text` より優先 |



## 例

### ローカルのドキュメントフォルダをインデックス化して検索

```bash
$ pip install roughsearch

$ roughsearch init notes.duckdb --language ja
$ roughsearch add notes.duckdb ./notes --glob "*.md"
$ roughsearch search notes.duckdb "ニンジャ"
```

### メタデータとフィルタを使った Python 組み込み利用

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

### API サーバとして起動し、curl から検索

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

### 一括追加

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

## 出力形式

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

## REST API エンドポイント

| メソッド     | パス                | 説明                |
| -------- | ----------------- | ----------------- |
| `GET`    | `/health`         | 死活監視              |
| `GET`    | `/stats`          | 言語別のドキュメント数       |
| `POST`   | `/documents`      | 単一ドキュメントを追加       |
| `POST`   | `/documents/bulk` | 複数ドキュメントを追加       |
| `GET`    | `/documents`      | ドキュメント一覧を取得       |
| `GET`    | `/documents/{id}` | ID でドキュメントを取得     |
| `PUT`    | `/documents/{id}` | 既存ドキュメントを更新       |
| `DELETE` | `/documents/{id}` | ドキュメントを論理削除       |
| `POST`   | `/purge`          | 論理削除済みドキュメントを物理削除 |
| `POST`   | `/search`         | 全文検索              |
| `POST`   | `/reindex`        | FTS インデックスを再構築    |
| `POST`   | `/optimize`       | DB のチェックポイント作成と圧縮 |


## 注意事項

* **書き込み後は基本的に reindex が必要です。** 組み込み `Client.add()` / `Client.add_documents()` はデフォルトでは `reindex()` が必要です。HTTP API では `POST /documents` / `POST /documents/bulk` / `PUT /documents/{id}` に `?reindex=true` を付けると、その書き込みをすぐ検索に反映できます。
* **single writer 前提です。** DuckDB は同時書き込みをサポートしていません。サーバプロセスは 1 つ、書き込み処理も同時に 1 つにしてください。
* **デフォルトでは localhost で起動します。** 外部に公開する場合は、nginx などのリバースプロキシを利用してください。


## ライセンス
MIT — 詳細は [LICENSE](LICENSE) を参照してください。

powered by [Sudachi](https://github.com/WorksApplications/Sudachi): Apache License v2.0
