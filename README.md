# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch（ラフサーチ）" width="340">

[English](README-en.md)

Roughsearch は、日本語と英語に対応した Python の検索ライブラリです。検索サーバーを用意せずに、手元のリストや文書を検索できます。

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

`rank()` は一致した項目をスコア順に返します。「イーハトーヴォ」のように綴りを覚えていない地名でも、ひらがなやローマ字で読みを途中まで入力すれば見つかります。

## インストール

開発版（0.2.0a4）を使うには、Python 3.14 以上、Rust 1.91 以上、Git が必要です。

```sh
python -m pip install "roughsearch[core] @ git+https://github.com/sumeshi/roughsearch.git@develop"
```

`[core]` で日本語辞書も一緒にインストールされます。容量を抑えたい場合は `[small]`、人名や地名などの固有名詞を多く扱う場合は `[full]` を選べます。

旧辞書で作ったインデックスは、元の文書から新しいディレクトリに作り直してください。ユーザー辞書（`.dic`）も Sudachi 0.7.0 で、検索時と同じシステム辞書を使って再ビルドしてください。

## 使い方

| 用途 | 呼び出し方 | 戻り値 |
| --- | --- | --- |
| 文字列に検索語が含まれるか調べる | `rs.match(query, text)` | `True` / `False` |
| リストから候補を選ぶ | `rs.rank(query, items)` | 一致した元の要素をスコア順に並べたリスト |
| タイトルと本文をまとめて検索する | `rs.search(query, docs)` | 一致した文書のリスト |
| 登録済みの文書を繰り返し検索する | `index.search(query)` | ID、スコア、抜粋などを含む検索結果 |
| [検索結果を順に読み出す](docs/index.md#検索結果を順に読み出す) | `index.scan(query)` / `index.scan_ids(query)` | 一致した文書または ID を1件ずつ返すイテレータ |
| [入力中に検索する](docs/index.md#入力中の検索) | `index.search_stream(queries)` | 最新の入力と検索結果を返す非同期イテレータ |

### 文字列を照合する

読みで検索した場合も、元の文章のどこが一致したかを表示できます。

```python
import roughsearch as rs

text = "あのイーハトーヴォのすきとおった風"
print(rs.match("いーは", text))      # True
print(rs.highlight("いーは", text))  # あの<mark>イーハトーヴォ</mark>のすきとおった風
```

### タイトルや本文で検索する

タイトルだけを検索するには `rank()` の `key` で対象を指定します。`search()` は既定で `title` と `body` の両方を検索します。どちらも元の辞書を返すため、検索結果から文書の ID を取得できます。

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

項目名が異なる場合は `fields=["name", "description"]` のように指定できます。上位 5 件だけを取得するには `limit=5` を渡します。

### 検索条件を変える

空白で区切ると、すべての語を含む文書を検索します。最後の語は途中まで入力しても一致します。特定の語を除くには、先頭に `-` を付けます。

| 検索語 | オプション | 一致するタイトル |
| --- | --- | --- |
| `いーは` | 既定 | 夏の風景 |
| `夏 風` | 既定 | 夏の風景 |
| `風 -猫` | 既定 | 夏の風景 |
| `風 猫` | `mode="any"` | 両方 |
| `イーハトーヴォ 風` | `mode="all"` | 夏の風景 |
| `イーハトーヴォ 風` | `mode="phrase"` | 該当なし（間に「のすきとおった」があるため） |

`mode="all"` は各語の完全一致を求めます。`mode="phrase"` では指定した順に語が隣り合う場合だけ一致します。質問文から重要な語を選んで検索する場合は `mode="natural"` を使います。

入力ミスを許容するには `fuzzy=True` を指定します。

```python
import roughsearch as rs

titles = ["Reset your password", "Update your profile"]
print(rs.rank("pasword", titles, fuzzy=True))
# ['Reset your password']
```

## 長い文章を検索する

同じ文章を繰り返し検索するときは `Index` に登録します。`split="line"` を指定すると、行ごとに検索できます。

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

`hit.content` は本文、`hit.snippet` は一致箇所を強調した HTML です。`context()` で前後の文章も取得できます。

ファイルを検索する場合は `index.add_file("sample.txt", split="sentence")` で 1 文ずつ登録できます。[サンプルの取得方法][sample]

### AI に渡す文章を絞る

`mode="auto"` では、フレーズ一致から始めて、結果が足りないときに前方一致、入力ミスを許す検索、質問の重要語による検索へと条件を緩めます。たとえば「ねこ」の入力候補が「猫」だけなら、「山猫」を含む一節も下位に表示します。

- `max_chars=4000` は検索結果の本文を合計 4,000 文字以内に収めます。
- `diversify=True` は似た文章の重複を減らし、異なるファイルの結果を優先します。
- `Index("docs.index")` のように保存先を指定すると、次回の起動時も検索できます。同じパスのファイルを再登録すると古い箇所も含めて置き換わります。

### カテゴリで絞り込む

`filters` で検索対象を絞り込み、`facets` でカテゴリごとの件数を集計できます。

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

登録する順番は ID、タイトル、本文、メタデータです。同じ ID を指定すると更新でき、`index.delete(2)` で削除できます。次のページは同じ条件に `cursor=page.next_cursor` を加えて取得します。最後のページでは `next_cursor` が `None` になります。

## 日本語の解析

検索せずに、名詞や単語の読みだけを取り出すこともできます。

```python
import roughsearch as rs

text = "あのイーハトーヴォのすきとおった風"
print(rs.nouns(text))      # ['イーハトーヴォ', '風']
print(rs.reading("風"))    # カゼ
print(rs.romaji("風"))     # kaze
```

`rs.tokenize(text)` は単語のリストを返します。品詞、原形、読み、文字位置も必要な場合は `rs.analyze(text)` を使います。

## ブラウザで試す

Python をインストールせずに、自分の文章や100 件のサンプル文書を検索できます。単語ごとに色が付き、検索語との一致度が高いほど濃く表示されます。

GitHub にログインし、[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** の `roughsearch-offline` をダウンロードして展開し、`roughsearch-playground.html` を開きます。

[<img src="docs/token-search.png" alt="「青」と「青い」の一致箇所と文書の検索結果" width="560">](docs/token-search.png)

## 検索速度の目安

短い例文を `Index` に登録し、「認証」で検索して上位 10 件の抜粋を取得しました。検索時間は初回を除く 30 回の中央値です。

| 文書数 | 登録時間 | 検索時間 | 最大メモリ使用量 |
| ---: | ---: | ---: | ---: |
| 10,000 | 0.81 s | 0.29 ms | 153 MiB |
| 100,000 | 11.25 s | 1.11 ms | 166 MiB |

Linux（4 vCPU）、Python 3.15.2、Core 辞書で[計測](benchmarks/measure.py)しました。メモリ使用量は計測中に観測したプロセス全体の最大値です。文書の長さや検索語によって結果は変わります。

## ライセンス

Roughsearch は [MIT ライセンス](LICENSE)、[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。

例文は[青空文庫](https://www.aozora.gr.jp/)の宮沢賢治『[ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html)』と夏目漱石『[吾輩は猫である](https://www.aozora.gr.jp/cards/000148/card789.html)』から抜粋しました。[デモ全10作品の出典・入力者・校正者](demo/books.json)

[sample]: demo/README.md#青空文庫の原文で検索する
