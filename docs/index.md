# roughsearch の Python API

- [日本語の解析](#日本語の解析)
- [文字列の照合](#文字列の照合)
- [辞書による抽出と置換](#辞書による抽出と置換)
- [重複候補の検出](#重複候補の検出)
- [一時的な検索](#一時的な検索)
- [保存と一括更新](#保存と一括更新)
- [長文と会話履歴の検索](#長文と会話履歴の検索)
- [検索モード](#検索モード)
- [絞り込みと検索結果](#絞り込みと検索結果)
- [集計とページ送り](#集計とページ送り)
- [サジェストと関連文書](#サジェストと関連文書)
- [順位と検索理由](#順位と検索理由)
- [辞書の選択](#辞書の選択)
- [開発と計測](#開発と計測)

## 日本語の解析

解析だけならインデックスは不要です。標準辞書はプロセス内で共有します。[デモ](../demo/README.md)では、[トークン別・品詞別に色分けした文章](tokens.png)で A・B・C を切り替え、語の区切りやトークン数の違いを確認できます。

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

### 読み・原形・文章の加工

```python
import roughsearch as rs

assert rs.normalize("Ｐｙｔｈｏｎ ｺｰﾋｰ") == "python コーヒー"
assert rs.hiragana("東京都") == "とうきょうと"
assert rs.katakana("とうきょうと") == "トウキョウト"
assert rs.lemmas("昨日食べました") == ["昨日", "食べる"]
assert rs.sentences("今日は晴れ。明日は雨。") == ["今日は晴れ。", "明日は雨。"]
assert rs.furigana("住んでいます") == "<ruby>住<rt>す</rt></ruby>んでいます"
assert rs.similarity("株式会社山田商店", "山田商店株式会社") == 1.0
```

- `normalize` は NFKC 正規化と小文字化を行います。`hiragana` と `katakana` は識別子や記号の表記を残します。
- `lemmas` は名詞・形容詞・形状詞・副詞・動詞の辞書形を返します。`sentences` は句点、疑問符、感嘆符、英文の末尾のピリオド、改行で簡易分割します。略語や引用文では余分に分割する場合があります。
- `furigana` は原文をエスケープした HTML を返します。読みと共通の送り仮名をルビの外に置きます。
- `similarity` は正規化した内容語の出現回数からコサイン類似度を計算します。語順は問わず、片方に内容語がなければ 0 です。文の意味や肯定・否定の違いは判定しません。

## 文字列の照合

```python
import roughsearch as rs

line = "🍣 OAuth2の認証について"
assert rs.match("にんしょう", line)
assert rs.score("認証", line) > rs.score("にんしょう", line) > 0
assert rs.highlight("にんしょう", line) == "🍣 OAuth2の<mark>認証</mark>について"

matcher = rs.compile("にんしょう")
assert list(filter(matcher.match, ["認証", "承認"])) == ["認証"]
match, = matcher.matches(line)
assert line[match.start:match.end] == "認証"
assert match.kind == "reading" and match.score == 4.0
assert matcher.highlight("A < B") == "A &lt; B"
```

`rs.compile(query, *, mode="prefix", fuzzy=False, variants=True, dictionary="auto", user_dict=None)` は検索語の解析結果を保持する `Matcher` を返します。`match(text)`、`score(text)`、`matches(text)`、`highlight(text)` を呼び出せます。単発なら `rs.match(query, text)`、`rs.score(query, text)`、`rs.highlight(query, text)` に同じ検索オプションを渡せます。

これらは索引を作らずに1文字列を照合します。スコアは一致の種類、語数、語順・近さで決まります。頻度やフィールドの重みを使う `Index` とは尺度が異なります。`natural` では入力内の頻度順で最大32語を選びます。不一致のスコアは 0 です。`highlight` は一致しなかった場合も全文をエスケープします。

同じ文書に強い一致と弱い一致が混在しても、それぞれの箇所が返ります。たとえば `rs.compile("認").matches("認証と承認")` は、前方一致の「認証」と部分一致の「認」を返します。同じ検索語で同じ箇所に重なる候補は最も強い一致を優先します。

各 `Match.score` はその箇所の一致の種類で決まる点数です。単語一致は 16、前方一致は 8、読み一致は 4、読みの前方一致は 2 です。たとえば `rs.compile("青").matches("青、青い。")` では「青」は 16、「青い」は 8 になります。`Matcher.score(text)` は検索語ごとの最も強い一致や語の近さなどで決まるため、各箇所の点数を単純に足しても求められません。[デモの本文検索](token-search.png)ではこの点数でトークンの濃淡を変えています。

## 辞書による抽出と置換

`rs.extract(text, entities, *, variants=True, readings=False)` は、代表名をキー、別名のリストを値とする辞書を受け取ります。代表名自体も検索対象です。戻り値は初出順の代表名で、同じ名前は1回だけ返します。

```python
import roughsearch as rs

terms = {"東京": [], "東京大学": ["東大"], "Python": ["パイソン"]}
text = "🍣 東大でＰＹＴＨＯＮを学び、東京大学でパイソンを教える"
assert rs.extract(text, terms) == ["東京大学", "Python"]

extractor = rs.Extractor(terms)
matches = extractor.matches(text)
assert [m.term for m in matches] == ["東京大学", "Python", "東京大学", "Python"]
assert text[matches[0].start:matches[0].end] == "東大"
assert rs.extract("とうきょう", terms, readings=True) == ["東京"]

assert rs.replace("東大でPython3を学ぶ", {"東大": "東京大学", "Python": "Py"}) == "東京大学でPython3を学ぶ"
assert rs.replace("Ａ B", {"A": "B", "B": "C"}, variants=True) == "B C"
```

同じ辞書を繰り返し使う場合は `rs.Extractor(entities, ...)` を作成し、`extract(text)` または `matches(text)` を呼び出します。`matches` は出現ごとに代表名 `term`、元の表記 `text`、文字位置 `start` と `end` を持つ `Match` を返します。

- Sudachi の分割モード A で、語の先頭から末尾まで一致する範囲を選びます。重なる場合は開始位置が早い方を、同じ位置から始まる場合は長い方を優先します。
- `variants=True` では Unicode NFKC、英字の小文字化、ひらがなからカタカナへの変換を適用します。同じ表記が複数の代表名を指すと `ValueError` になります。
- `readings=True` では読みの一致も許可します。同じ範囲では表記の一致が優先され、複数の代表名に共通する読みだけでは候補を選びません。

`rs.replace(text, replacements, *, variants=False)` は元の語をキー、置換後の文字列を値として受け取ります。既定では表記が一致した箇所だけを置換します。読みの一致は使いません。空文字で削除でき、置換した部分は再度照合しません。抽出と置換の両方で `dictionary` と `user_dict` を指定できます。

## 重複候補の検出

`rs.duplicates(items, *, key=None, threshold=0.85, company_names=True, readings=True)` は、文字列やレコードから確認用のペアを返します。

```python
import roughsearch as rs

shops = [{"name": n} for n in ["株式会社山田商店", "山田商店（株）", "ヤマダ商店"]]
pairs = rs.duplicates(shops, key=lambda shop: shop["name"])
assert [(p.left_index, p.right_index, p.reason) for p in pairs] == [
    (0, 1, "company"), (0, 2, "reading"), (1, 2, "reading")
]
assert pairs[0].left is shops[0] and pairs[0].right is shops[1]
```

| `reason` | 判定内容 |
|---|---|
| `exact` | 元の文字列が一致 |
| `normalized` | NFKC、小文字化、前後の空白の除去で一致 |
| `company` | 先頭・末尾の株式会社、有限会社、合同会社、（株）、（有）、（同）を除くと一致 |
| `reading` | 読みが同じで、漢字表記が競合しない |
| `tokens` | 内容語の出現回数に基づくコサイン類似度がしきい値以上 |

上から順に判定し、最初の4種類はスコアを1にします。`company_names=False` で法人格の除去を、`readings=False` で読みの比較を無効にできます。`threshold` は 0 より大きく 1 以下で、既定では 0.85 以上のペアを返します。空白だけの項目は無視します。

結果はスコアの降順、同点なら入力位置の順です。スコアは同一人物や同一企業である確率を示すものではありません。自動で統合せず、候補を確認できます。同じ名前が多いと組み合わせは件数の2乗に比例して増えます。

## 一時的な検索

`rs.rank(query, items, *, key=None, limit=None)` は各要素を `Matcher.score` で直接採点し、一致した要素をスコアの高い順に返します。同点の場合は入力順を保ちます。文字列以外の要素には `key` で文字列を取り出す関数を指定します。

```python
import roughsearch as rs

users = [{"address": s} for s in ["大阪市", "東京都", "東京駅"]]
assert rs.rank("とうきょう", users, key=lambda u: u["address"], limit=1) == [users[1]]
matcher = rs.compile("pyhton", fuzzy=True)
assert matcher.rank(iter(["Rust", "Python"])) == ["Python"]
```

`rank` は `rs.compile` と同じ検索オプションを受け取ります。すべての候補を1回ずつ走査し、`limit` を指定すれば上位の要素だけを保持します。繰り返し同じ検索語を使う場合は `matcher.rank(items, key=..., limit=...)` を呼び出せます。

`rs.search(query, documents, *, fields=None, limit=20, offset=0, mode="prefix", fuzzy=False, variants=True)` は一時的に索引を作り、元の要素をスコア順に返します。文字列のリストや辞書のジェネレーターを渡せます。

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
- `add(id, body, *, title="", metadata=None, tags=())` と `upsert` は、同じ ID のタイトル、本文、タグ、メタデータをすべて置き換えます。`delete(id)` は未登録の ID にも使えます。
- `upsert_many(documents, *, batch_size=1000)` は `(id, body)`、`(id, title, body)`、`(id, title, body, metadata)`、`(id, title, body, metadata, tags)` を順に読み込みます。同じ ID では最後の登録が残ります。
- `delete_many(ids, *, batch_size=1000)` は ID をまとめて削除します。重複や未登録の ID は無視します。
- 登録と削除は、途中で失敗しても確定済みのバッチが残ります。`batch_size=None` は入力全体をメモリに展開し、一括で確定するか全件を取り消します。
- 同じディレクトリには書き込み可能なインスタンスを1つ、`read_only=True` の読み手を複数開けます。各プロセスで個別に開き、読み手の `reload()` で最新の確定内容を反映します。読み取り専用の配置にも、隠しファイル `.tantivy-meta.lock` を含むディレクトリ全体を使ってください。

### 入力中の検索

`Index.search_stream()` に検索欄の値を非同期で渡すと、入力と検索結果の組が返ります。インデックスは検索欄を開いている間、同じものを使い回します。

```python
import asyncio
from roughsearch import Index

async def inputs():
    for text in ["い", "いー", "いーは"]:
        yield text

async def main():
    with Index() as index:
        index.add(1, "あのイーハトーヴォのすきとおった風")
        async for query, hits in index.search_stream(inputs(), limit=5):
            print(query, [hit.content for hit in hits])

asyncio.run(main())
# いーは ['あのイーハトーヴォのすきとおった風']
```

- 既定の前方一致検索を別スレッドで実行します。`filters` と `fuzzy` も指定できます。
- 検索中に入力が変わると、古い結果を破棄し、最新の入力だけを次に検索します。実行中の検索は完了まで続きます。連続する同じ入力は無視し、空欄には空のリストを返します。
- 検索欄ごとにストリームを分けてください。途中でループを抜ける場合は `async with contextlib.aclosing(index.search_stream(inputs())) as stream:` で入力の読み取りも終了できます。

### 差分同期と統計

```python
import roughsearch as rs

with rs.Index(weights={"title": 2, "tags": 1.5, "body": 1}) as index:
    index.add("old", "旧版")
    docs = [("new", "API ガイド", "認証の手順", {"rev": 1}, ["Python", "SDK"])]
    changes = index.sync(docs, deleted_ids=["old"])
    assert (changes.added, changes.updated, changes.deleted) == (1, 0, 1)
    assert index.sync(docs).unchanged == 1
    assert index.search("python")[0].tags == ("Python", "SDK")
    stats = index.stats()
    assert stats.documents == 1 and stats.vocabulary > 0
    print(stats.size_bytes, stats.segments)
```

`sync(documents, *, deleted_ids=(), prune=False)` は入力をメモリ上に展開し、登録済みの内容と比較します。新規・変更・明示的な削除を1回の書き込みで反映します。同一 ID の重複はエラーになり、全体を取り消します。大規模な初期登録は `upsert_many`、以後は更新のあった行を `sync` に渡す方法が向いています。

**全件同期**　`prune=True` は入力にない既存文書をすべて削除します。空の入力の場合も同様です。元データの全件を渡す場合に限って指定してください。

`stats()` は有効な文書数、異なる単語の総数、セグメント数、Tantivy が報告するセグメントの使用バイト数を返します。語彙には読みや N-gram を含めません。セグメント統合で古いファイルが消えた場合、容量だけは最新のファイルから取得します。単語辞書を走査するため、検索ごとの呼び出しは避けてください。

**旧版からの切り替え**　0.2.0a4 で識別子の検索に対応したため、以前のインデックスは再作成が必要です。保存形式やシステム辞書の種類・版、ユーザー辞書の内容が異なると `ValueError` を返します。自動移行は行いません。元の文書から新しいディレクトリに再登録してください。DuckDB 版の `.duckdb` ファイルは [専用クライアント](duckdb-ja.md) で開きます。

## 長文と会話履歴の検索

`add_file(path)` は指定したファイルを読み、`add_text(path, text)` は渡した文章を登録します。戻り値は登録した区間の数です。同じパスで再登録すると、そのパスの古い区間を一度に置き換えます。空文字を登録すると削除できます。保存先を指定しておけば、次回は元ファイルを読み直す必要がありません。

```python
from roughsearch import Index

with Index() as index:
    text = "あのイーハトーヴォのすきとおった風、\n夏でも底に冷たさをもつ青いそら、\nうつくしい森で飾られたモリーオ市"
    index.add_text("ポラーノの広場", text, split="line")
    hit = index.search("もりーお", mode="auto", max_chars=200, diversify=True)[0]
    assert hit.line_start == hit.line_end == 3
    assert text[hit.start:hit.end] == hit.content
    print(index.context(hit, before=1, after=0))
```

| `split` | 分割単位 |
| --- | --- |
| `"paragraph"` | 空行で区切った段落を指定文字数までまとめる。通常のテキストの既定値 |
| `"markdown"` | 行頭の `#` で始まる見出しごとに分け、見出しをタイトルにする。`.md` と `.markdown` の既定値 |
| `"sentence"` | 句点、感嘆符、疑問符、文末のピリオド、改行で区切る |
| `"line"` | 改行ごとに分ける。会話やログ向け |

- 登録時の `max_chars` は 1 区間の上限で、既定は 1,200 文字です。長い行もこの長さで分割します。`overlap` は次の区間に残す直前の文字数です。既定は 0 で、上限未満を指定します。インデックスを作らずに分割する場合は `rs.chunks(text, split="markdown")` を使えます。
- `hit.path` は登録時の名前です。`add_file()` はファイルパスもタグとして検索対象にします。`add_text()` の名前は出典としてだけ使います。行番号は 1 始まりで末尾を含みます。`start` と `end` は 0 始まりで末尾を含みません。ファイルの改行は読み込み時に LF に統一します。既定は UTF-8 です。`encoding` で変更できます。
- `index.context(hit, before=1, after=1)` は、前後の区間と一致した区間の全文を順にリストで返します。重複部分も残ります。更新で元の区間が失われた場合は再検索してください。`_rs_` で始まるメタデータ名は予約済みです。

### 検索条件と文字数の調整

`index.search()` と `index.search_ids()`、`rs.search()` で `mode="auto"` を使えます。フレーズ一致、既定の検索、入力ミスを許した検索、重要語の検索の順に不足分を補います。除外語とフィルターは引き継ぎます。日本語の単語を 2 文字以上入力した場合、フレーズ検索と前方一致検索の各段階で入力どおりの表記を含むタイトルや本文を優先します。5 文字未満の語だけなら自動では誤字を許容しません。重要語で補うのは異なる語が 2 つ以上一致する場合です。段階ごとにスコアの尺度が異なるため、結果は返された順に使用してください。

かな 2 文字以上の検索で候補が足りない場合、補完候補が漢字 1 字の 1 件だけで、その読みが入力と一致するときは、その字を含む複合語を下位に追加します。「ねこ」で「猫」が見つかったときの「山猫」などです。「はし」に「橋」と「箸」の両方が候補に出る場合は広げません。文字が共通でも意味が異なる場合があるため、この動作は自動検索に限定しています。

`index.search()` の追加オプションは組み合わせて使えます。

- `max_chars` は返す `hit.content` の合計文字数です。最後の区間は、異なる検索語が最も多く収まる箇所を中心に切り出します。タイトル、HTML の抜粋、メタデータは含みません。LLM のトークン数とは異なります。`hit.matches` の本文位置は切り出し前の区間を基準にするため、表示位置は `match.start - hit.content_offset` です。
- `diversify=True` は空白や大文字小文字の違いを吸収して重複を除きます。40 文字以上の本文では連続 5 文字の出現回数を比較し、長い方の 90% 以上が共通なら先頭の結果を残します。同じファイルの 2 件目以降はほかのファイルの後に回します。
- 日時や重要度による並べ替えと重複排除は、上位 `candidates` 件（既定 100、最低でも `offset + limit` 件）を対象にします。全件からの抽出が必要な条件には `filters` を使います。

### 新しい記録や重要な記録を優先する

```python
from datetime import timedelta
import roughsearch as rs

with rs.Index() as index:
    index.add(1, "読書会は月曜", metadata={"date": "2026-01-01", "priority": 0.1})
    index.add(2, "読書会は水曜", metadata={"date": "2026-01-08", "priority": 0.8})
    recent = rs.Recency("date", half_life=timedelta(days=7))
    hits = index.search("読書会", recency=recent, importance="priority")
    print(hits[0].content)
```

日時は ISO 形式の文字列または Unix 秒です。時差を省略すると UTC として扱います。新しさによる加点は登録直後に元のスコアの `weight` 倍（既定 1）、`half_life` ごとに半減します。`importance` には 0〜1 の数値が入った項目名を指定します。両方を指定すると加点を合算します。項目がなければ加点しません。

### 外部の検索結果と統合する

`rs.fuse()` に同じ ID 体系の順位リストを渡すと、RRF で統合した ID を返します。同じリスト内の重複は初出だけを使います。順位は 1 始まりで、各リストの `weight / (k + 順位)` を合計します。`k` の既定は 60、同点は初出順です。

```python
import roughsearch as rs

lexical = ["風", "森"]
semantic = ["森", "空"]
assert rs.fuse(lexical, semantic) == ["森", "風", "空"]
```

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

### 読みと表記ゆれ

```python
import roughsearch as rs

with rs.Index() as index:
    index.upsert_many([(1, "認証トークン"), (2, "佐藤太郎"), (3, "東京都渋谷区"), (4, "Python API")])
    for q in ("にんsh", "ninnsyou", "にんしょうと", "ninshoutookun"):
        assert index.search_ids(q) == [1]
    assert index.suggest("さとうたろ") == ["佐藤太郎"]
    index.add(5, "ログインAPIを使う")
    assert index.search_ids("ログインAPI") == [5]
    assert index.search_ids("とうきょうとしぶやく") == [3]
    assert index.search_ids("tokyo") == [3]
    assert index.search_ids("パイソン えーぴーあい") == [4]
```

隣接する読みを最大8語、カナの UTF-8 表現で192バイトまで連結します。空白・句読点・対象外の助詞・フィールドの境界を越えません。人名・地名の読みは Sudachi の辞書に依存します。固有の読みはユーザー辞書で指定できます。

`variants=True` は `ninsyou`、`ninnshou`、`tokyo`、かなに続く未確定の英字、一部の異体字、`Python` や `API` など[登録済みの英語名](../rust/variants.rs)のカナ読みを検索候補に加えます。長音の省略などで別の語にも一致する場合があります。`Index(variants=False)` で追加の展開と漢字から同音語への照合を無効にできます。通常のかな・ローマ字検索と読みの連結は有効です。設定を変えても索引の再作成は不要です。

### コードやパスを検索する

`getUserById` は `get id`、`HTTPConnectionError` は `http error`、`src/roughsearch/index.py` は `index.py` で検索できます。`search_documents` のような名前は `search documents` でも検索できます。元の文字列も検索対象に残ります。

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

- `search(query, limit=20, *, offset=0, mode="prefix", filters=None, fuzzy=False)` は `Hit` のリストを返します。`id`、`score`、`title`、`tags`、`snippet`、`metadata`、`matches` を参照できます。抜粋は原文を HTML エスケープし、該当箇所を `<mark>` で囲みます。タイトルとメタデータは元の値です。
- `search_ids()` は同じ条件と順位で ID だけを返し、本文の取得と抜粋の生成を省きます。
- `count(query, *, mode="prefix", filters=None, fuzzy=False)` はページ分割前の総件数を返します。

同じキーで複数の値を許すときは `{"in": ["api", "worker"]}` を指定します。候補が空なら一致する文書はありません。

数値、日付（`YYYY-MM-DD`）、タイムゾーン付きの日時には `gt`、`gte`、`lt`、`lte` を使えます。上下限は同じ種類で指定します。整数と小数はまとめて比較し、真偽値や数値に見える文字列は除外します。

### ログの検索に組み込む

元のレコードの ID を文書 ID にすると、`search_ids()` の結果からアプリ側で詳細を取得できます。本文には検索したいメッセージを、`metadata` には絞り込みや集計に使う項目を登録します。

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many([
        (101, "", "接続がタイムアウト", {"host": "a", "at": "2026-01-02T09:00:00+09:00"}),
        (102, "", "接続が完了", {"host": "b", "at": "2026-01-02T00:05:00Z"}),
    ])
    filters = {
        "host": {"in": ["a", "b"]},
        "at": {"gte": "2026-01-02T00:00:00Z", "lt": "2026-01-02T01:00:00Z"},
    }
    page = index.search_page(None, filters=filters, facets=["host"])
    assert page.facets["host"] == {"a": 1, "b": 1}
    assert index.search_ids("タイムアウト", filters=filters) == [101]
    assert index.search_ids(None, filters=filters, sort_by="at") == [102, 101]
```

`None` を検索語にすると、指定した条件だけで検索します。少なくとも1つの条件が必要です。標準のスコアはすべて 0 で、時刻順にするには `sort_by` を指定します。空文字列 `""` の検索結果は常に空です。

日時は秒まで書き、末尾に `Z` または `+09:00` のような時差を付けます。小数秒は9桁まで指定できます。範囲検索では UTC に換算し、完全一致や `in` では元の文字列を比較します。時系列ソートに対応する前のインデックスは、新しいディレクトリに作り直してください。

### 時系列で並べる

`search()`、`search_ids()`、`search_page()` に `sort_by="at"` を渡すと、一致した全文書から日時が新しい順に返します。古い順には `descending=False` を加えます。日付だけの値は UTC の午前0時として扱います。指定したキーがない場合や、値が日付・日時として読めない場合は、どちらの順でも末尾に並びます。

同じ日時ならスコア順、同点ならインデックス内の順です。`group_by` と併用すると、並べたときに各グループの先頭に来る文書を返します。`mode="auto"`、`recency`、`importance`、`diversify` との併用はできません。

### 検索結果を順に読み出す

一致する文書をすべて処理するには `scan()`、ID だけなら `scan_ids()` を使います。最初の1件を読み出した時点の状態を保つので、途中で追加や削除があっても結果は変わりません。

```python
from roughsearch import Index

with Index() as index:
    index.upsert_many((i, "接続完了") for i in range(1000))
    ids = index.scan_ids("接続", batch_size=100)
    index.delete_many(ids, batch_size=200)
    assert index.count("接続") == 0
```

各イテレータはインデックス内の順で1件ずつ返します。`batch_size` は内部で一度に読み出す件数です（既定は256件）。検索条件には `mode`、`filters`、`fuzzy` が使えます。スコア順や時刻順で読みたい場合は `search_page()` を使ってください。途中で処理をやめる場合はイテレータの `close()` で読み取り中の状態を解放できます。

## 集計とページ送り

```python
import roughsearch as rs

with rs.Index() as index:
    index.upsert_many([
        (1, "ワイヤレスイヤホン", "通勤用", {"brand": "A", "price": 9000, "date": "2026-01-20"}),
        (2, "ワイヤレスイヤホン", "運動用", {"brand": "B", "price": 8000, "date": "2026-02-01"}),
        (3, "ワイヤレスイヤホン", "防水", {"brand": "B", "price": 12000, "date": "2026-02-02"}),
    ])
    filters = {"price": {"lte": 10000}, "date": {"gte": "2026-01-01"}}
    page = index.search_page("ワイヤレスイヤホン", limit=1, filters=filters, facets=["brand"])
    assert page.total == 2 and page.facets == {"brand": {"A": 1, "B": 1}}
    assert page.next_cursor
    more = index.search_page("ワイヤレスイヤホン", limit=1, filters=filters, cursor=page.next_cursor)
    assert more.next_cursor is None and more.hits[0].id != page.hits[0].id
    grouped = index.search_page("ワイヤレスイヤホン", group_by="brand")
    assert grouped.total == 3 and grouped.group_count == len(grouped.hits) == 2
```

- `search_page` は一致した全件を走査し、ページ内の文書だけを読み出して抜粋を作ります。上位だけが必要なら `search` や `search_ids` が使えます。
- `total` と `facets` はフィルター適用後、グループ化・ページ分割前の文書数に基づきます。欠けたキーは集計しません。集計値は Python の辞書キーなので `1` と `True` などは合算されます。同じ項目では型をそろえてください。
- `group_by="article_id"` で各記事の最高得点の文書を1件ずつ返します。キーのない文書は個別に残します。`group_count` はグループ化後の総件数です。
- 次ページには同じ検索語・モード・絞り込み・グループ・並び順・検索設定と `cursor=page.next_cursor` を渡します。末尾のカーソルは `None` です。更新・セグメントの統合で参照先が変わった場合や、条件が異なる場合は `ValueError` になるため先頭から検索し直してください。

## サジェストと関連文書

```python
from roughsearch import Index

with Index() as index:
    index.add(1, "認証トークンの更新")
    index.add(2, "認証トークンの確認")
    index.add(3, "図書館の場所")
    assert index.suggest("ninsho") == ["認証"]
    assert index.cooccurrences("にんしょう", limit=1) == [("トークン", 2)]
    assert index.similar(1)[0].id == 2
    reason = index.explain("にんしょ", 2)
    assert reason.matches[0].kind == "reading_prefix"
```

`suggest(prefix, limit=10, *, filters=None)` は、表記、かな、ローマ字のいずれかで始まる語の原文表記を、該当する文書数の多い順に返します。通常の単語候補を優先し、見つからない場合は連続した読みと表記ゆれの候補を返します。削除した文書や絞り込み条件から外れた文書は集計しません。

`cooccurrences(query, limit=10, *, mode="prefix", filters=None, fuzzy=False)` は、検索条件に合う全文書の保存済みトークンを使って、検索語と一緒に現れる語を `(正規化した語, 文書数)` のリストで返します。検索に一致した箇所は除き、タイトル・本文・タグで同じ語が繰り返されても1文書につき1回だけ数えます。文書数の降順、同数なら語の昇順に並べます。`limit` は返す語の数を指定します。

`similar(document_id, limit=10, *, offset=0, filters=None)` はタイトルを2回、本文とタグを各1回数えて重要語を選び、共通の語や読みを持つ文書を検索します。元の文書は除外します。存在しない ID は `KeyError` になります。`filters` は返す文書に適用します。

`natural` と `similar` は頻度順の先頭256語を候補にし、出現頻度と文書頻度に基づく重みが高い32語までを使います。文書頻度はタイトル・本文・タグの件数の合計を文書数で上限処理した近似値です。外部 API の呼び出しはありません。

## 順位と検索理由

`explain(query, id, *, mode="prefix", filters=None, fuzzy=False)` は該当文書の `score` と `matches` を返します。各一致には `field`（`title`、`body`、`tags`）、`kind`（一致の種類）、`term`（照合語）、`text`（原文表記）、`score`（一致の種類による点数）が入ります。該当しなければ `None` です。`hit.matches` でも同じ一致箇所を取得できます。`start` と `end` はフィールドごとの文字位置で、`original[m.start:m.end] == m.text` です。タグの原文は `"\n".join(hit.tags)` です。JavaScript で扱うときは `Array.from(text)` でコードポイント単位にします。

`nin` を入力した場合の例です。

| 一致の種類 | `kind` | 例 | 基準点 |
|---|---|---|---:|
| 正規化した単語の完全一致 | `exact` | nin | 16 |
| 単語の前方一致 | `prefix` | ninja | 8 |
| 読みの完全一致 | `reading` | ニン | 4 |
| 読みの前方一致 | `reading_prefix` | 認証 | 2 |
| 原文の部分一致 | `partial` | winning | 1 |
| タイプミス | `fuzzy` | pin | 0.5 |

- `variant`（表記ゆれ）は1.6点、`variant_prefix` は0.8点が基準です。語順の一致と近さは、検索対象を変えずに加点します。512バイト以内の検索で2〜16語なら、活用や助動詞を残した連続一致に最大8点を加えます。「ログインできる」「ログインできません」などは直前の語と肯定・否定を組み合わせて評価します。否定の意味を文全体から推論する機能はありません。
- フィールドの重みは `Index(weights={"title": 1.2, "body": 1.0, "tags": 1.1})` が既定です。各値は0より大きく1000以下で、指定した項目だけを変更できます。Tantivy の [DisjunctionMaxQuery](https://docs.rs/tantivy/0.27.0/tantivy/query/struct.DisjunctionMaxQuery.html) で、単語と読みの最も強い一致に他の一致の合計の15%を加えます。フレーズは位置情報付きの BM25 で評価します。
- 単語と読みの完全一致、6文字までの前方一致、部分一致には BM25 で出現頻度や文書長を反映します。調整幅は基準点の10%以内です。7文字以上の前方一致は語彙の範囲検索を使います。
- 前方一致は日本語1文字、英数字・ローマ字2文字からです。部分一致用の N-gram は漢字1文字、日本語を含む2〜4文字、ASCII 3〜4文字を登録します。「証ト」で「認証トークン」を検索できます。
- 同義語（`synonym`）は置換先の語の平均点を0.75倍します。単語、部分一致、タイプミス、同義語の同じ候補への重複加点は抑えます。スコアは同じクエリ内で比較してください。

## 辞書の選択

`Analyzer`、`Index`、モジュール直下の解析・検索関数は `dictionary` と `user_dict` を受け取ります。`index.analyzer` でそのインデックスと同じ辞書を使えます。

| `dictionary` | インストール時の指定 | 用途 |
|---|---|---|
| `"core"` | `roughsearch[core]` | 日常語、一般的な複合語 |
| `"small"` | `roughsearch[small]` | メモリ使用量を抑える。複合語が短く分かれることがある |
| `"full"` | `roughsearch[full]` | より多くの固有名詞、複合語 |

辞書はそれぞれ独立したオプションです。`dictionary="auto"`（既定）はインストール済みの辞書を Core、Small、Full の順に探します。別の環境で保存した索引を開くときは、作成時の辞書とバージョンをそろえ、必要に応じて `Index(path, dictionary="small")` のように指定してください。

ソースから `uv run --locked --no-dev python` で起動すると Core を使えます。Small だけを試す場合は `uv run --locked --no-default-groups --extra small python` とします。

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
        assert index.search_ids("サーチキャット") == [1]
```

Sudachi の `ubuild` で同じシステム辞書を使って作成した `.dic` ファイルにも対応します。英数字の識別子を含む独自の語は、識別子の切り出しより先に適用される CSV を使うと一語として扱えます。

## 開発と計測

Python 3.14 以上、Rust 1.91 以上、[uv](https://docs.astral.sh/uv/) を使います。次の手順で開発版をビルドし、SudachiDict Core を使える状態で Python を起動できます。

```sh
git clone --branch develop --depth 1 https://github.com/sumeshi/roughsearch.git
cd roughsearch
uv run --locked --no-dev python
```

初回ビルドで Cargo が Sudachi.rs を GitHub から取得します。テストや計測を行う場合は Python を終了し、同じディレクトリで目的のコマンドを実行してください。

```sh
uv run --locked pytest
uv run --locked pytest tests/test_relevance.py
uv run --locked python benchmarks/measure.py --documents 10000 --repeat 30
uv run --locked python benchmarks/updates.py
uv run --locked python benchmarks/compare.py
uv run --locked python benchmarks/retrieval.py --mode auto --repeat 10
uv run --locked python benchmarks/matcher.py
uv run --locked --no-dev python demo/server.py
uv build -C 'build-args=--compatibility pypi --locked'
```

[検索品質の評価](../benchmarks/retrieval.py)にはデモの抜粋 100 件と技術文書、コード、ログ、会話、FAQ の例を合わせた 132 件を使います。正解のある 38 問は上位 10 件での再現率、最初の正解の逆順位、順位を考慮した利得を質問ごとに求めて平均します。正解のない 4 問は別に集計します。

| 検索方法 | Recall@10 | MRR@10 | nDCG@10 |
| --- | ---: | ---: | ---: |
| 0.2.0a3 既定 | 0.676 | 0.651 | 0.654 |
| 0.2.0a4 既定 | 0.808 | 0.783 | 0.786 |
| 0.2.0a4 自動 | 1.000 | 1.000 | 1.000 |

0.2.0a4 は Python 3.15.2 と Core 辞書 20261015 で再計測し、更新前と同じ結果でした。0.2.0a3 の値は Python 3.13 と Core 辞書 20260116 での計測値です。開発時に参照した小規模な問題集なので、未知のデータでの精度を保証する値ではありません。たとえば「ねこ」の正解に「山猫」、「とら」の正解に「猛虎」を含めています。自動検索の複合語への展開はこの 2 問をもとに調整しました。上位 10 件に含まれるすべての文書が正解という意味ではありません。

`--sources` を指定すると、このリポジトリの Python と Rust ファイルを登録し、関数の定義 10 件が上位 5 件に入るかを確認します。出典のファイル名、行番号、本文の文字位置も照合します。

同じスクリプトで SQLite FTS5（unicode61、前方一致の AND 検索）、ripgrep（インストール済みの場合、大文字小文字を無視した固定文字列検索）も試せます。`--meilisearch /path/to/meilisearch` を追加すると一時ディレクトリでローカルサーバーを起動します。Meilisearch 1.60.1 で確認しました。検索構文、順位付け、プロセス起動や通信の有無が異なるので、時間の比較には注意が必要です。

[検索精度のテストデータ](../benchmarks/relevance.json) は小規模な日英混在の文書と、期待する上位集合・順位条件の組み合わせです。テストでは ID、抜粋付き検索、総件数の整合性も確認します。

`matcher.py` は短文10件の単発照合・コンパイル済み照合・一時索引での順位付き検索を比べます。[デモ](../demo/server.py) は `127.0.0.1:8765` に起動します。ポートは `--port` で指定できます。

`updates.py` は一時ディレクトリで日本語の文書を1,000件ずつ登録・同期・削除し、各操作と残った12,000件の ID 取得にかかった時間の中央値をミリ秒で出力します。

`measure.py` は一時ディレクトリに合成文書を登録し、登録速度、ディスク使用量、プロセスの RSS（約10ミリ秒間隔のサンプリング）、ウォームアップ後の検索時間の中央値と95パーセンタイルを JSON で出力します。検索は上位10件です。`--dictionary` と `--batch-size` で実行条件を変えられます。

実データは UTF-8 の JSON Lines 形式で、1行ごとに `body` と任意の `id`、`title`、`metadata` を指定します。`uv run --locked python benchmarks/measure.py --input docs.jsonl --query 認証` で抜粋付き検索と ID 検索を計測できます。`--facet host` を加えるとホスト別の件数集計を含む検索時間も計測します。入力ファイルの読み込み時間も登録時間に含みます。

`compare.py` は DuckDB 版と `Index` について、短い合成文書1万件の一括登録、上位10件の取得、1件更新を比較します。DuckDB 版は再構築やメタデータ取得も含みます。

### 検索履歴を時系列で評価する

会話やメモの更新を含む履歴は、1 行 1 件の JSONL ファイルで再生できます。次の例では、日程変更後に古い曜日が返らないか、削除後に結果が残っていないかを確認します。

```jsonl
{"op":"upsert","id":1,"body":"読書会は月曜日です。"}
{"op":"query","query":"読書会","relevant":[1],"evidence":"月曜日"}
{"op":"upsert","id":1,"body":"読書会は水曜日です。"}
{"op":"query","query":"読書会","relevant":[1],"evidence":"水曜日"}
{"op":"delete","id":1}
{"op":"query","query":"読書会","relevant":[]}
```

```sh
python benchmarks/retrieval.py --history history.jsonl --mode auto --limit 5 --max-chars 1000
```

- `upsert` は同じ ID の文書を置き換えます。`title` と `metadata` も指定できます。`query` には `filters` を指定できます。
- `relevant` はその時点で登録済みの正解 ID のリストです。空リストは該当なし、指定を省略した検索は時間の集計だけに使います。
- `evidence` には正解文書から返したい原文の一部を指定します。文字数制限で必要な箇所が落ちた場合も `missing_evidence_lines` に行番号が出ます。`incomplete_lines` は正解 ID の取りこぼし、`false_positive_lines` は該当なしの検索で結果が返った行です。

履歴はローカルのメモリ上で再生し、集計値と行番号だけを出力します。実際の履歴はリポジトリの外に保存してください。
