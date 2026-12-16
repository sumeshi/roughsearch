# Roughsearch

<img src="docs/roughsearch.svg" alt="Roughsearch（ラフサーチ）" width="340">

[English](README-en.md)

Roughsearch は、日本語と英語に対応した Python の検索ライブラリです。検索サーバーを用意せずに、手元のリストや文書を検索できます。

宮沢賢治『[ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html)』の一節を、読点で区切って検索してみます。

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

このページの例には Python 3.11 以上と Roughsearch の開発版（0.2.0a4）を使います。

GitHub にログインし、[開発版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/publish-binary-pypi.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** からお使いの OS 用の `packages-*` をダウンロードし、展開したフォルダーで次のコマンドを実行します。

```sh
python -m pip install --find-links=. --only-binary=roughsearch "roughsearch[core]==0.2.0a4"
```

`[core]` で日本語辞書も一緒にインストールされます。容量を抑えたい場合は `[small]`、人名や地名などの固有名詞を多く扱う場合は `[full]` を選べます。

0.2.0a3 以前のインデックスは、元の文書から新しいディレクトリに作り直してください。

## 使い方

| 用途 | 呼び出し方 | 戻り値 |
| --- | --- | --- |
| 文字列に検索語が含まれるか調べる | `rs.match(query, text)` | `True` / `False` |
| リストから候補を選ぶ | `rs.rank(query, items)` | 一致した元の要素をスコア順に並べたリスト |
| 作品名と本文をまとめて検索する | `rs.search(query, books)` | 一致した作品のリスト |
| 登録済みの作品を繰り返し検索する | `index.search(query)` | ID、スコア、抜粋などを含む検索結果 |

### 文字列を照合する

読みで検索した場合も、元の文章のどこが一致したかを表示できます。

```python
import roughsearch as rs

text = "あのイーハトーヴォのすきとおった風"
print(rs.match("いーは", text))      # True
print(rs.highlight("いーは", text))  # あの<mark>イーハトーヴォ</mark>のすきとおった風
```

### 作品名や本文で検索する

作品名だけを検索するには `rank()` の `key` で対象を指定します。`search()` は既定で `title` と `body` の両方を検索します。どちらも元の辞書を返すため、検索結果から作品の ID を取得できます。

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

項目名が異なる場合は `fields=["name", "description"]` のように指定できます。上位 5 件だけを取得するには `limit=5` を渡します。

### 検索条件を変える

空白で区切ると、すべての語を含む作品を検索します。最後の語は途中まで入力しても一致します。特定の語を除くには、先頭に `-` を付けます。

| 検索語 | オプション | 上の例で一致する作品 |
| --- | --- | --- |
| `いーは` | 既定 | ポラーノの広場 |
| `ポラーノ 風` | 既定 | ポラーノの広場 |
| `風 -猫` | 既定 | ポラーノの広場 |
| `風 猫` | `mode="any"` | 両方 |
| `イーハトーヴォ 風` | `mode="all"` | ポラーノの広場 |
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

同じ文章を繰り返し検索するときは `Index` に登録します。次の例では『ポラーノの広場』の一節を読点の位置で改行し、1 行ずつ検索します。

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

`hit.content` は本文、`hit.snippet` は一致箇所を強調した HTML です。`context()` で前後の文章も取得できます。

### 青空文庫の全文で試す

リポジトリのルートで次のコマンドを実行すると、青空文庫の公式サイトから『ポラーノの広場』を取得し、「いーは」で全文を検索します。

```sh
python demo/aozora.py --query いーは --save polano.txt
```

保存が不要な場合は `--save polano.txt` を省略できます。保存した本文を別のプログラムから検索するには、`index.add_file("polano.txt", split="sentence")` で 1 文ずつ登録します。行番号はルビや入力者注を取り除いたファイルに対応します。

### AI に渡す文章を絞る

`mode="auto"` では、フレーズ一致から始めて、結果が足りないときに前方一致、入力ミスを許す検索、質問の重要語による検索へと条件を緩めます。たとえば「ねこ」の入力候補が「猫」だけなら、「山猫」を含む一節も下位に表示します。

- `max_chars=4000` は検索結果の本文を合計 4,000 文字以内に収めます。
- `diversify=True` は似た文章の重複を減らし、異なるファイルの結果を優先します。
- `Index("books.index")` のように保存先を指定すると、次回の起動時も検索できます。同じパスのファイルを再登録すると古い箇所も含めて置き換わります。

### 作家で絞り込む

「風」か「猫」が登場する作品のうち、宮沢賢治の作品だけを探します。`filters` を外して `facets` を指定すると、作家ごとの件数も分かります。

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

登録する順番は ID、作品名、本文、メタデータです。同じ ID を指定すると更新でき、`index.delete(2)` で削除できます。次のページは同じ条件に `cursor=page.next_cursor` を加えて取得します。最後のページでは `next_cursor` が `None` になります。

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

Python をインストールせずに、自分の文章や青空文庫の小説から選んだ 100 件の抜粋を検索できます。単語ごとに色が付き、検索語との一致度が高いほど濃く表示されます。

GitHub にログインし、[ブラウザ版のビルド一覧](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop)から成功したビルドを開きます。**Artifacts** の `roughsearch-offline` をダウンロードして展開し、`roughsearch-playground.html` を開きます。

[<img src="docs/token-search.png" alt="「青」と「青い」の一致箇所と小説の検索結果" width="560">](docs/token-search.png)

## 検索速度の目安

短い例文を `Index` に登録し、「認証」で検索して上位 10 件の抜粋を取得しました。検索時間は初回を除く 30 回の中央値です。

| 文書数 | 登録時間 | 検索時間 | 最大メモリ使用量 |
| ---: | ---: | ---: | ---: |
| 10,000 | 0.89 s | 0.37 ms | 143 MiB |
| 100,000 | 10.44 s | 1.19 ms | 151 MiB |

Linux（4 vCPU）、Python 3.13、Core 辞書で[計測](benchmarks/measure.py)しました。メモリ使用量は計測中に観測したプロセス全体の最大値です。文書の長さや検索語によって結果は変わります。

## ライセンス

Roughsearch は [MIT ライセンス](LICENSE)、[Sudachi](https://github.com/WorksApplications/Sudachi) は Apache License 2.0 です。
