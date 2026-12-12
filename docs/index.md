# roughsearch の Python API

- [日本語の解析](#日本語の解析)
- [一時的な検索](#一時的な検索)
- [保存と一括更新](#保存と一括更新)
- [検索モード](#検索モード)
- [絞り込みと検索結果](#絞り込みと検索結果)
- [サジェストと関連文書](#サジェストと関連文書)
- [順位と検索理由](#順位と検索理由)
- [辞書の選択](#辞書の選択)
- [開発と計測](#開発と計測)

## 日本語の解析

解析だけならインデックスは不要です。標準辞書はプロセス内で共有します。

```python
import roughsearch as rs

text = "東京都で検索エンジンを作った。"
assert rs.nouns(text) == ["東京都", "検索エンジン"]
assert rs.nouns(text, mode="A") == ["東京", "都", "検索", "エンジン"]
assert rs.tokenize("OAuth2で認証") == ["OAuth2", "で", "認証"]
assert rs.reading("認証") == "ニンショウ"
assert rs.romaji("認証") == "ninshou"
assert rs.keywords("認証トークンを更新する方法を教えてください") == ["認証", "トークン", "更新"]

for t in rs.analyze(text):
    assert text[t.start:t.end] == t.surface
    print(t.surface, t.lemma, t.normalized, t.pos, t.subpos, t.reading, t.romaji)
```

| 関数 | 返り値 | 既定の分割 |
|---|---|---|
| `analyze(text)` | 助詞、記号を含む `Token` のリスト。空白は省略 | A |
| `tokenize(text)` | 原文に現れた表記のリスト | A |
| `nouns(text)` | 名詞のリスト。順序と重複を保持 | C |
| `reading(text)` | カタカナの読み。空白と識別子を保持 | C |
| `romaji(text)` | 読みをローマ字に変換した文字列 | C |
| `keywords(text, limit=10)` | 正規化した重要語。頻度の高い順、同数なら初出順 | A 固定 |

Sudachi の分割モードは短単位の `"A"`、中間の `"B"`、複合語をまとめる `"C"` から選べます。辞書によって結果が変わります。`Token.start` と `end` は Python の文字位置で、終端を含みません。例えば「作っ」の `lemma` は「作る」、`reading` は「ツクッ」です。

`OAuth2`、`C++`、`Node.js`、`HTTP/2` などの識別子は一語として扱います。品詞は「名詞」、細分類は「識別子」とし、英語の文法上の品詞判定は行いません。検索用の語は全角・半角と大文字・小文字を正規化します。`keywords()` は名詞、動詞、形容詞、識別子から「方法」「教える」「how」「the」などの一般語を除きます。

## 一時的な検索

`rs.search(query, documents, *, fields=None, limit=20, offset=0, mode="prefix", fuzzy=False)` は一時的に索引を作り、元の要素をスコア順に返します。文字列のリストや辞書のジェネレーターを渡せます。

```python
import roughsearch as rs

assert rs.search("にんしょう", ["認証", "検索"]) == ["認証"]

items = [{"id": 9, "description": "Python API"}, {"id": 8, "description": "Rust SDK"}]
assert rs.search("pyhton", items, fields=["description"], fuzzy=True)[0] is items[0]
```

辞書の検索対象は既定で `title` と `body` です。`fields` で指定した `title` 以外の文字列は、改行でまとめて本文として扱います。欠損値と `None` は読み飛ばします。結果を元の要素に戻すため、全要素への参照を保持します。大きなデータや繰り返しの検索には `Index` を使ってください。

## 保存と一括更新

`Index()` はメモリ上に、`Index(path)` は専用ディレクトリにインデックスを作ります。`close()` または `with` の終了で解放します。書き込みは確定後すぐに検索へ反映します。

```python
from roughsearch import Index

with Index("articles.index") as writer:
    writer.add(1, "OAuth2の設定", title="認証", metadata={"team": "api"})
    writer.upsert_many(((i, f"API ガイド {i}") for i in range(2, 2002)), batch_size=500)
    with Index("articles.index", read_only=True) as reader:
        assert reader.search_ids("oauth2") == [1]
        writer.delete(1)
        reader.reload()
        assert reader.search_ids("oauth2") == []
```

- ID は空でない文字列か整数です。`1` と `"1"` は別の ID です。
- `add(id, body, *, title="", metadata=None)` と `upsert` は、同じ ID のタイトル、本文、メタデータをすべて置き換えます。`delete(id)` は未登録の ID にも使えます。
- `upsert_many(documents, *, batch_size=1000)` は `(id, body)`、`(id, title, body)`、`(id, title, body, metadata)` を順に読み込みます。同じ ID では最後の登録が残ります。
- 途中で失敗しても、確定済みのバッチは残ります。`batch_size=None` は入力全体をメモリに展開し、一括で確定するか全件を取り消します。
- 同じディレクトリには書き込み可能なインスタンスを1つ、`read_only=True` の読み手を複数開けます。各プロセスで個別に開き、読み手の `reload()` で最新の確定内容を反映します。読み取り専用の配置にも、隠しファイル `.tantivy-meta.lock` を含むディレクトリ全体を使ってください。

**旧試作版からの切り替え**　保存形式やシステム辞書の種類・版、ユーザー辞書の内容が異なると `ValueError` を返します。自動移行は行いません。元の文書から新しいディレクトリに再登録してください。DuckDB 版の `.duckdb` ファイルは [専用クライアント](duckdb-ja.md) で開きます。

## 検索モード

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many([(1, "OAuth2の認証トークンを更新する"), (2, "認証の手順"), (3, "申請の承認")])
    assert index.search_ids("oauth2 にんしょ") == [1]
    assert index.search_ids("認証トークンを更新する方法を教えて", mode="natural")[0] == 1
    assert index.search_ids("認証トークン", mode="phrase") == [1]
    assert index.search_ids("認証 -OAuth2") == [2]
```

| `mode` | 挙動 |
|---|---|
| `prefix`（既定） | 全語が必要。最後の語は前方一致、短い部分一致も許可。末尾の空白で入力を確定 |
| `all` | 正規化した単語または読みで全語が一致。前方一致と部分一致は無効 |
| `any` | いずれかの語が一致。一致した語のスコアを加算 |
| `natural` | 質問から重要語を抽出し、いずれかが一致した文書を検索。語の頻度と珍しさで重み付け |
| `phrase` | 同一のタイトルまたは本文中で、正規化した語が同じ順に隣接。空白は無視し、助詞と記号を含めて照合 |

空白で区切った語の先頭に `-` を付けると除外できます。例えば `"Python -Django"` です。空のクエリや除外語だけのクエリは空の結果になります。

`fuzzy=True` では、3〜64文字の正規化語について、挿入、削除、置換、隣接文字の入れ替えのいずれか1回まで許容します。入力した検索語自体は変更しません。`phrase` との併用はできません。

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "パソコンの設定")
    index.synonyms({"PC": ["パソコン", "personal computer"]})
    assert index.search_ids("PCの設定") == [1]
    index.synonyms({})
    assert index.search_ids("PC") == []
```

`synonyms(mapping)` はそのインスタンスの検索用の同義語を置き換えます。展開は指定方向に1段だけ行い、保存済みの索引には影響しません。複数語の置換先では全語を要求します。`phrase` のフレーズ自体には同義語を展開しません。

## 絞り込みと検索結果

```python
from roughsearch import Index

with Index() as index:
    index.add("a", "認証の手順", metadata={"team": "api", "published": True})
    index.add("b", "認証の草案", metadata={"team": "api", "published": False})
    filters = {"team": "api", "published": True}
    assert index.count("認証", filters=filters) == 1
    hit = index.search("認証", limit=10, offset=0, filters=filters)[0]
    assert hit.id == "a" and hit.metadata == filters
    assert hit.snippet == "<mark>認証</mark>の手順"
```

`filters` はすべてのキーと値が一致する文書に対象を絞ります。スコアには加算せず、上位件数を決める前に適用します。キーは空でない文字列、値は文字列、整数、有限の浮動小数点数、真偽値、`None` です。`1`、`"1"`、`True` は区別します。未登録のキーは `None` にも一致しません。

- `search(query, limit=20, *, offset=0, mode="prefix", filters=None, fuzzy=False)` は `Hit` のリストを返します。`id`、`score`、`title`、`snippet`、`metadata` を参照できます。抜粋は原文を HTML エスケープし、該当箇所を `<mark>` で囲みます。タイトルとメタデータは元の値です。
- `search_ids()` は同じ条件と順位で ID だけを返し、本文の取得と抜粋の生成を省きます。
- `count(query, *, mode="prefix", filters=None, fuzzy=False)` はページ分割前の総件数を返します。

## サジェストと関連文書

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "認証トークンの更新")
    index.add(2, "認証トークンの確認")
    index.add(3, "図書館の場所")
    assert index.suggest("ninsho") == ["認証"]
    assert index.similar(1)[0].id == 2
    reason = index.explain("にんしょ", 2)
    assert reason.matches[0].kind == "reading_prefix"
```

`suggest(prefix, limit=10, *, filters=None)` は、表記、かな、ローマ字のいずれかで始まる語の原文表記を、該当する文書数の多い順に返します。入力は1語です。削除した文書や絞り込み条件から外れた文書は集計しません。

`similar(document_id, limit=10, *, offset=0, filters=None)` はタイトルを2回、本文を1回数えて重要語を選び、共通の語や読みを持つ文書を検索します。元の文書は除外します。存在しない ID は `KeyError` になります。`filters` は返す文書に適用します。

`natural` と `similar` は頻度順の先頭256語を候補にし、出現頻度と文書頻度に基づく重みが高い32語までを使います。文書頻度はタイトルと本文の件数の合計を文書数で上限処理した近似値です。外部 API の呼び出しはありません。

## 順位と検索理由

`explain(query, id, *, mode="prefix", filters=None, fuzzy=False)` は該当文書の `score` と `matches` を返します。各一致には `field`（タイトルか本文）、`kind`（一致の種類）、`term`（照合語）、`text`（原文表記）が入ります。該当しなければ `None` です。

`nin` を入力した場合の例です。

| 一致の種類 | `kind` | 例 | 基準点 |
|---|---|---|---:|
| 正規化した単語の完全一致 | `exact` | nin | 16 |
| 単語の前方一致 | `prefix` | ninja | 8 |
| 読みの完全一致 | `reading` | ニン | 4 |
| 読みの前方一致 | `reading_prefix` | 認証 | 2 |
| 原文の部分一致 | `partial` | winning | 1 |
| タイプミス | `fuzzy` | pin | 0.5 |

- タイトルは本文の1.2倍です。Tantivy の [DisjunctionMaxQuery](https://docs.rs/tantivy/0.27.0/tantivy/query/struct.DisjunctionMaxQuery.html) で、単語と読みの最も強い一致に他の一致の合計の15%を加えます。フレーズは位置情報付きの BM25 で評価します。
- 単語と読みの完全一致、6文字までの前方一致、部分一致には BM25 で出現頻度や文書長を反映します。調整幅は基準点の10%以内です。7文字以上の前方一致は語彙の範囲検索を使います。
- 前方一致は日本語1文字、英数字・ローマ字2文字からです。部分一致用の N-gram は漢字1文字、日本語を含む2〜4文字、ASCII 3〜4文字を登録します。「証ト」で「認証トークン」を検索できます。
- 同義語（`synonym`）は置換先の語の平均点を0.75倍します。単語、部分一致、タイプミス、同義語の同じ候補への重複加点は抑えます。スコアは同じクエリ内で比較してください。

## 辞書の選択

`Analyzer`、`Index`、モジュール直下の解析・検索関数は `dictionary` と `user_dict` を受け取ります。`index.analyzer` でそのインデックスと同じ辞書を使えます。

| `dictionary` | インストール時の指定 | 用途 |
|---|---|---|
| `"core"` | 標準 | 日常語、一般的な複合語 |
| `"small"` | `roughsearch[small]` | メモリ使用量を抑える。複合語が短く分かれることがある |
| `"full"` | `roughsearch[full]` | より多くの固有名詞、複合語 |

追加オプションは Core に別の辞書を追加します。使用する辞書は明示的に指定してください。ソースから試す場合は `uv run --locked --no-dev --extra full python` などで起動できます。

ユーザー辞書には UTF-8 のヘッダーなし CSV を使えます。1行に表記とかなの読みを指定します。3列目に正規化形も指定できます。表記と正規化形には空白を含められません。表記は大文字・小文字も含めて原文と照合し、同じ位置から始まる候補は最長のものを固有名詞として扱います。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from roughsearch import Index

with TemporaryDirectory() as directory:
    path = Path(directory) / "terms.csv"
    path.write_text("検索猫X,サーチキャット\n", encoding="utf-8")
    with Index(user_dict=path) as index:
        index.add(1, "検索猫Xを使う")
        assert index.search_ids("さーちきゃ") == [1]
```

Sudachi の `ubuild` で同じシステム辞書を使って作成した `.dic` ファイルにも対応します。英数字の識別子を含む独自の語は、識別子の切り出しより先に適用される CSV を使うと一語として扱えます。

## 開発と計測

Python 3.11 以上、Rust 1.91 以上、uv を使います。初回ビルドで Cargo が Sudachi.rs を GitHub から取得します。

```sh
uv run --locked pytest
uv run --locked pytest tests/test_relevance.py
uv run --locked python benchmarks/measure.py --documents 10000 --repeat 30
uv run --locked python benchmarks/compare.py
uv build -C 'build-args=--compatibility pypi --locked'
```

[検索精度のテストデータ](../benchmarks/relevance.json) は小規模な日英混在の文書と、期待する上位集合・順位条件の組み合わせです。テストでは ID、抜粋付き検索、総件数の整合性も確認します。

`measure.py` は一時ディレクトリに合成文書を登録し、登録速度、ディスク使用量、プロセスの RSS（約10ミリ秒間隔のサンプリング）、ウォームアップ後の検索時間の中央値と95パーセンタイルを JSON で出力します。検索は上位10件です。`--dictionary` と `--batch-size` で実行条件を変えられます。

実データは UTF-8 の JSON Lines 形式で、1行ごとに `body` と任意の `id`、`title`、`metadata` を指定します。`uv run --locked python benchmarks/measure.py --input docs.jsonl --query 認証` で抜粋付き検索と ID 検索を計測できます。入力ファイルの読み込み時間も登録時間に含みます。

`compare.py` は DuckDB 版と `Index` について、短い合成文書1万件の一括登録、上位10件の取得、1件更新を比較します。DuckDB 版は再構築やメタデータ取得も含みます。

GitHub Actions は Linux x86-64、Windows x64、macOS Universal 2 の wheel を作り、Python 3.11 でインストールとテストを行います。`develop` では配布物を成果物として保存します。
