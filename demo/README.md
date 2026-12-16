# Roughsearch のデモ

[デモ](../docs/tokens.png)では、入力中の本文と、青空文庫の小説 10 作品から選んだ抜粋 100 件を同時に検索できます。

初期表示には、宮沢賢治『[ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html)』の一節を使っています。改行と字下げを含む 259 文字を、Sudachi の A（短単位）で 139 トークン、B（中単位）と C（長単位）で各 137 トークンに分割します。

- 背景色の境目がトークンの区切りです。文章を貼り付けると、文字数とトークン数が更新されます。入力は 2 万文字までです。
- 語にカーソルを合わせるかタップすると、原文での位置、品詞、原形、正規化形、読み、ローマ字を確認できます。「品詞別」では凡例を選ぶと該当する品詞を強調します。
- 「読み」「ローマ字」で表示を切り替えられます。結果欄のコピーボタンで、表示中のトークンを空白区切りでコピーできます。

### 本文と小説の抜粋を検索する

検索語を入力すると、[一致したトークンと小説の抜粋](../docs/token-search.png)が同じページに表示されます。本文では元の色を保ち、スコアが高いほど濃く表示します。検索モードとあいまい検索は本文と抜粋の両方に適用されます。

| 検索語 | 『ポラーノの広場』の一致箇所とスコア | 一致した抜粋 |
| --- | --- | --- |
| 青 | 青（単語一致 16）、青い（前方一致 8） | 10 件 |
| モリ | 森（読み一致 4）、モリーオ（前方一致 8） | 4 件 |
| いーは | イーハトーヴォ（読みの前方一致 2）が 2 か所 | 2 件 |

原文全体を `rs.compile(query).matches(text)` と同じ処理で検索します。検索語は 100 文字までです。一致が複数のトークンをまたぐ場合はすべてを強調し、1 つのトークンに複数の一致が重なった場合は最高点を使います。件数は原文上の同じ範囲を 1 件と数えます。検索欄で Enter を押すと次の一致に、Shift + Enter で前の一致に移動します。Esc で検索を解除できます。

### 小説の一節を読む

検索欄の右下にある文書数を押すと、[抜粋の一覧](documents.tsv)に移動します。検索対象は抜粋の本文です。作家名で絞り込んでも、エディター内の検索結果は変わりません。

- 「青」で作家を「宮沢賢治」に絞ると、『ポラーノの広場』の 3 か所が見つかります。
- 「ねこ」や「neko」で、夏目漱石『吾輩は猫である』と萩原朔太郎『猫町』から各 4 件が見つかります。
- [「れもん」で検索](../docs/playground.png)して最初の一節を開くと、「檸檬」と「レモンエロウ」のスコアの違いを確認できます。

検索結果を選び、「この一節を解析」を押すと、その抜粋だけをエディターに読み込みます。「元の本文に戻す」で検索語を保ったまま入力中の文章に戻れます。

### 収録作品と出典

各作品から 10 か所ずつ選びました。作品名のリンクは青空文庫の図書カードです。

- 宮沢賢治『[ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html)』
- 夏目漱石『[吾輩は猫である](https://www.aozora.gr.jp/cards/000148/card789.html)』
- 芥川龍之介『[蜘蛛の糸](https://www.aozora.gr.jp/cards/000879/card92.html)』
- 梶井基次郎『[檸檬](https://www.aozora.gr.jp/cards/000074/card424.html)』
- 新美南吉『[ごん狐](https://www.aozora.gr.jp/cards/000121/card628.html)』
- 有島武郎『[一房の葡萄](https://www.aozora.gr.jp/cards/000025/card211.html)』
- 中島敦『[山月記](https://www.aozora.gr.jp/cards/000119/card624.html)』
- 伊藤左千夫『[野菊の墓](https://www.aozora.gr.jp/cards/000058/card647.html)』
- 萩原朔太郎『[猫町](https://www.aozora.gr.jp/cards/000067/card641.html)』
- 国木田独歩『[春の鳥](https://www.aozora.gr.jp/cards/000038/card1057.html)』

### 青空文庫の原文で検索する

リポジトリのルートで次のコマンドを実行すると、青空文庫公式の図書カードからテキスト ZIP を取得し、全文から「イーハトーヴォ」を探せます。

```sh
uv run --locked --no-dev python demo/aozora.py --query いーは
uv run --locked --no-dev python demo/aozora.py --book 檸檬 --query れもん
```

全文はメモリ上で扱います。必要な場合だけ `--save polano.txt` を指定すると、ルビと入力者注、書誌情報を除いた本文を UTF-8 で保存します。行番号は整形後の本文に対応します。

取得先は `https://www.aozora.gr.jp/cards/` 以下に限定しています。別のサイトへの転送やミラーへの切り替えは行いません。作品名と著者を確認し、取得したテキストの SHA-256 を表示します。

デモの抜粋は当初、第三者の保存版を経由して選定しました。配布用のビルドでは `python demo/aozora.py --verify-demo` で 10 作品を公式サイトから取得し直し、各抜粋が該当作品に含まれることを空白・改行を除いて照合します。取得や照合に失敗すると配布を中止します。[各作品の底本・入力者・校正者](books.json)もデモに収録しています。

書誌情報は[青空文庫の利用規準](https://www.aozora.gr.jp/guide/kijyunn.html)に従い、青空文庫の作家別作品一覧と各作品ファイルから抜粋・整形しました（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)）。

### 分割モードを比較する

「例文を選ぶ」で「複合語」を選び、A・B・C を切り替えると「東京都」と「検索エンジン」の区切りが変わります。

| モード | 分割結果 |
| --- | --- |
| A | 東京 / 都 / で / 検索 / エンジン / を / 作っ / た / 。 |
| B | 東京都 / で / 検索 / エンジン / を / 作っ / た / 。 |
| C | 東京都 / で / 検索エンジン / を / 作っ / た / 。 |

## ブラウザで試す

[Browser playground](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml?query=branch%3Adevelop) のビルドが成功すると、GitHub Actions の実行画面から次の成果物を取得できます。ダウンロードには GitHub へのログインが必要です。

- **roughsearch-offline** を展開して `roughsearch-playground.html` を開くと、Wasm と辞書を含む単一ファイルで試せます。約 101 MiB です。
- **roughsearch-website** は静的サイト用です。展開したディレクトリをそのまま HTTP 配信できます。`.wasm` は `application/wasm`、`.bin` は `application/octet-stream` で配信します。サブディレクトリでも動きます。

静的サイトでは、例文 5 件と小説の抜粋 100 件を事前に分割し、10 個の検索例とその途中までの文字列、`neko`、`remon`、`sora`、`mori` の各接頭辞も事前に計算しています。本文と検索欄では IME 変換を確定してから解析を始めます。前方一致であいまい検索がオフなら、文書の一覧や検索例をすぐに試せます。自由入力や別の検索条件を使ったとき、または「Wasm を起動」を押したときに、Wasm 本体と圧縮した SudachiDict Core（初回約 73 MiB）を読み込みます。辞書は利用可能ならブラウザの Cache Storage に保存します。展開後の辞書は約 193 MiB です。メモリの少ない端末では起動できない場合があります。

ブラウザ版は Web Worker で Rust を実行します。入力した文章・検索語をサーバーに送信しません。WebAssembly、モジュール形式の Worker、`DecompressionStream("gzip")` を使えるブラウザが必要です。ブラウザがローカルファイルを制限している場合は HTTP 配信を使ってください。

## ローカルで起動する

Python 版はリポジトリのルートで以下を実行し、[http://127.0.0.1:8765](http://127.0.0.1:8765) を開きます。

```sh
uv run --locked --no-dev python demo/server.py
```

| 実行環境 | 形態素解析 | 文書検索 |
| --- | --- | --- |
| WebAssembly | Python 版と共通の Rust 解析処理と Core 辞書 | `rs.compile()` と共通の直接照合。抜粋本文を採点 |
| Python サーバー | ローカルサーバーの `rs.analyze()` | `rs.Index()` による Tantivy の索引検索 |

入力候補はブラウザ版では一致した語、Python 版では `index.suggest()` で取得します。文書頻度などの影響で、両者のスコア・順位は異なる場合があります。

## 静的サイトをビルドする

Linux、Rust stable、uv、`patch` を使用します。リポジトリのルートで実行します。

```sh
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.130 --locked --bin wasm-bindgen
uv run --locked --no-dev python demo/build.py --standalone
python -m http.server 8765 --bind 127.0.0.1 --directory dist/playground
```

出力は `dist/playground/` と `dist/roughsearch-playground.html` です。静的サイトだけを作る場合は `--standalone` を省略できます。生成物は Git の管理外です。

`demo/build.py` はルートの Cargo.lock に記録された Sudachi.rs を `target/web/` へコピーし、外部プラグインの読み込みを無効化して 32 ビット用のハッシュ定数を補います。Python 版の依存元と Cargo のキャッシュは変更しません。辞書は SudachiDict Core 20261015 に固定し、ビルド時とブラウザで展開した後に SHA-256 を検証します。ライセンス情報は成果物に同梱します。

## Cloudflare で公開する

[Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) で、[wrangler.jsonc](../wrangler.jsonc) に指定した `dist/playground/` だけを配信します。公開先は `roughsearch.<アカウントのサブドメイン>.workers.dev` です。WebAssembly の処理は利用者のブラウザで動くため、サーバー側の実行コードは不要です。

上の手順でビルドするか、GitHub Actions の `roughsearch-website` を `dist/playground/index.html` が存在するように展開します。単一 HTML 版は [1 ファイル 25 MiB の上限](https://developers.cloudflare.com/workers/platform/limits/#static-assets) を超えるため、オフライン用に分けています。辞書は分割し、ファイル名に内容のハッシュを含めたものだけを [長期キャッシュ](./_headers) します。

Node.js 24 を使い、リポジトリのルートで次のコマンドを実行すると、公開せずに設定と配信対象を確認できます。

```sh
npx --yes wrangler@4.173.1 deploy --dry-run
npx --yes wrangler@4.173.1 dev --local
```

GitHub Actions では `--dry-run` まで実行します。公開するときは、対象の Cloudflare アカウントで `workers.dev` のサブドメインを設定し、次のコマンドを実行します。同じ名前の Worker がある場合はその Worker が更新されます。別の名前で公開するには `wrangler.jsonc` の `name` を変更してください。

```sh
npx --yes wrangler@4.173.1 login
npx --yes wrangler@4.173.1 deploy
```

## 検証

Chromium または Google Chrome と、Playwright を使います。単一 HTML も生成してから実行します。

```sh
uv run --locked --no-dev --with playwright python demo/verify.py
```

テストは一時 HTTP サーバーを起動し、IME 変換中の辞書読み込みの抑制、例文の表示、モードごとの分割、自由入力、スコアに応じた濃淡、一致箇所の移動、モバイル表示、検索とページ送りを確認します。静的サイトは辞書読み込み後、単一 HTML はページ読み込み後にブラウザをオフラインにして検証します。
