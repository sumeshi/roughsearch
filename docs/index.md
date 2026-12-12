# roughsearch.Index

`develop` で試作中の Python API。既存の `Client` は従来どおり DuckDB を使う。
`Index` は Tantivy を使い、既存の DuckDB ファイルを読み込まない。

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "OAuth2の認証トークンを更新する")
    index.add(2, "パスワードを変更する")

    assert index.search_ids("oauth2 にんしょう") == [1]
    hit = index.search("ninshou")[0]
    assert hit.snippet == "OAuth2の<mark>認証</mark>トークンを更新する"
```

## 保存と更新

`Index()` はメモリ上に作成する。`Index(path)` は専用のディレクトリを作成し、
次回以降は同じ場所から開く。同じディレクトリを同時に開けるのは1インスタンスまで。

```python
from roughsearch import Index

articles = [(10, "Python", "全文検索を実装する"), (20, "Rust", "検索エンジンを作る")]

with Index("articles.index") as index:
    index.upsert_many(articles)
    assert index.search_ids("検索エンジン") == [20]

with Index("articles.index") as index:
    index.upsert(20, "全文検索を実装する", title="Rust")
    index.delete(10)
    assert index.search_ids("全文検索", limit=10) == [20]
```

- ID は文字列か整数。`1` と `"1"` は異なる ID として扱う。
- `add` と `upsert` は同じ操作。同じ ID のタイトルと本文を置き換える。
- 各書き込みの完了時に変更を確定し、検索に反映する。`reindex()` は不要。
- `upsert_many` は `(id, body)` または `(id, title, body)` の iterable を受け取り、まとめて1回で確定する。同じ ID の最後の文書が残る。入力全体をメモリに展開するので、大量データは適宜分割する。

### 旧試作版のインデックス

旧版（`2800b1d`）で作成したディレクトリを開くと、保存済みのタイトルと本文から、初回のみ検索用の語を作り直す。削除済みの ID は除く。変更と形式のバージョンをまとめて確定するため、処理中は新旧データを置ける空き容量が必要。旧版も使う場合は、開く前にディレクトリのコピーを取っておく。

## 検索

日本語は Sudachi.rs の分割モード A で解析する。英数字は全角・半角と大文字・小文字を正規化し、`C++`、`Node.js`、`HTTP/2` などはそれぞれ1語として扱う。

複数語は AND 検索。各語はタイトルか本文のいずれかに一致すればよい。入力中の最後の語だけ前方一致も探す。末尾に空白を入れるとその語の入力を確定する。

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many([(1, "OAuth認証"), (2, "申請の承認"), (3, "認可")])
    assert index.search_ids("oauth nin") == [1]
    assert index.search_ids("にんしょ") == [1]
    assert index.search_ids("認")[-1] == 2  # 「承認」は部分一致
```

### 順位

`nin` を入力した場合の例。単語と読みを別々に索引に登録し、かなはローマ字に変換せずに検索できる。これにより「にんし」の段階でも「認証」が候補に残る。

| 一致の種類 | 例 | 基準点 |
|---|---|---:|
| 正規化した単語の完全一致 | nin | 16 |
| 単語の前方一致 | ninja | 8 |
| 読みの完全一致 | ニン | 4 |
| 読みの前方一致 | 認証 | 2 |
| 原文の部分一致 | winning | 1 |

- タイトルは本文の1.2倍。Tantivy の [DisjunctionMaxQuery](https://docs.rs/tantivy/0.27.0/tantivy/query/struct.DisjunctionMaxQuery.html) で、各語の最も強い一致に他の一致の合計の15%を加える。例えばタイトルと本文の両方にある文書や、単語と読みの両方が合う文書が上がる。複数語のスコアは加算する。
- 単語と読みの完全一致、6文字までの前方一致、部分一致には BM25 で出現頻度や文書長を反映する。調整幅は基準点の10%以内。7文字以上の前方一致は語彙の範囲検索を使う。スコアは同じ検索内で順位を比較するための値。
- 前方一致は日本語1文字、英数字・ローマ字2文字から。例えば `C` だけで `C++` や `C#` には一致しない。
- 部分一致は末尾の空白区切りの文字列に対する補助候補。同じ箇所が単語と部分一致の両方でヒットしても二重には加点しない。索引のサイズを抑えるため、連続した文字の N-gram を漢字1文字、日本語を含む2〜4文字、ASCII 3〜4文字に限定する。例えば「証ト」で「認証トークン」を検索できる。

- `search(query, limit=20, offset=0)` は `Hit` のリストを返す。`id`、`score`、`title`、`snippet` を参照できる。スニペットは原文を HTML エスケープし、一致箇所を `<mark>` で囲む。タイトルは原文のまま返す。
- `search_ids` は同じ順序で ID だけを返す。本文の読み出しとハイライト処理を省く。

## 開発

Python 3.11 以上、Rust 1.91 以上、uv を使用する。初回のビルドでは Cargo が Sudachi.rs を GitHub から取得する。辞書は既存の SudachiDict-full を共用する。

```sh
uv run --locked pytest
uv run --locked python benchmarks/compare.py
uv build -C 'build-args=--compatibility pypi'
```

比較スクリプトは一時ディレクトリに各実装のインデックスを作り、短い合成文書1万件の一括登録、同じ検索語での上位10件取得（ウォームアップ後30回の中央値）、1件更新にかかる時間を測る。初期化時間は含まない。`Client` は登録・更新時の再構築と検索時のメタデータ取得も含むため、結果は各 API を使った場合の目安となる。
