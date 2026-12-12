# Roughsearch のデモ

[トークナイザー](../docs/tokens.png)の初期表示には、宮沢賢治『[ポラーノの広場](https://www.aozora.gr.jp/cards/000081/card1935.html)』の一節を使っています。改行と字下げを含む 259 文字を、Sudachi の A（短単位）で 139 トークン、B（中単位）と C（長単位）で各 137 トークンに分割します。

- 背景色の境目がトークンの区切りです。文章を貼り付けると、文字数とトークン数が更新されます。入力は 2 万文字までです。
- 語にカーソルを合わせるかタップすると、原文での位置、品詞、原形、正規化形、読み、ローマ字を確認できます。「品詞別」では凡例を選ぶと該当する品詞を強調します。
- 「読み」「ローマ字」で表示を切り替えられます。結果欄のコピーボタンで、表示中のトークンを空白区切りでコピーできます。

### 本文を検索

「本文を検索」で[一致したトークンを強調](../docs/token-search.png)できます。元の色を保ち、スコアが高いほど濃く表示します。初期の文章では次の検索例を選べます。

| 検索語 | 一致箇所とスコア |
| --- | --- |
| 青 | 青（単語一致 16）、青い（前方一致 8） |
| モリ | 森（読み一致 4）、モリーオ（前方一致 8） |
| いーは | イーハトーヴォ（読みの前方一致 2）が 2 か所 |

原文全体を `rs.compile(query).matches(text)` と同じ処理で検索します。検索語は 100 文字までです。一致が複数のトークンをまたぐ場合はすべてを強調し、1 つのトークンに複数の一致が重なった場合は最高点を使います。件数は原文上の同じ範囲を 1 件と数えます。検索欄で Enter を押すと次の一致に、Shift + Enter で前の一致に移動します。Esc で検索を解除できます。

### 分割モードを比較する

「例文を選ぶ」で「複合語」を選び、A・B・C を切り替えると「東京都」と「検索エンジン」の区切りが変わります。

| モード | 分割結果 |
| --- | --- |
| A | 東京 / 都 / で / 検索 / エンジン / を / 作っ / た / 。 |
| B | 東京都 / で / 検索 / エンジン / を / 作っ / た / 。 |
| C | 東京都 / で / 検索エンジン / を / 作っ / た / 。 |

「文書検索」では 20 件のサンプルを使って、読みや前方一致、あいまい検索を試せます。検索結果を選ぶとスコアや一致箇所、Python コードを確認できます。

## ブラウザで試す

[Browser playground](https://github.com/sumeshi/roughsearch/actions/workflows/playground.yaml) のビルドが成功すると、GitHub Actions の実行画面から次の成果物を取得できます。ダウンロードには GitHub へのログインが必要です。

- **roughsearch-offline** を展開して `roughsearch-playground.html` を開くと、Wasm と辞書を含む単一ファイルで試せます。約 94 MiB です。
- **roughsearch-website** は静的サイト用です。展開したディレクトリをそのまま HTTP 配信できます。`.wasm` は `application/wasm`、`.bin` は `application/octet-stream` で配信します。サブディレクトリでも動きます。

静的サイトでは 5 つの例文と 3 つの検索例を Python で事前に処理しています。その他の文章や検索語の入力、文書検索または「Wasm を起動」で、初回に Wasm 本体と圧縮した SudachiDict Core（約 69 MiB）を読み込みます。辞書は利用可能ならブラウザの Cache Storage に保存します。展開後の辞書は約 207 MiB です。メモリの少ない端末では起動できない場合があります。

ブラウザ版は Web Worker で Rust を実行します。入力した文章・検索語をサーバーに送信しません。WebAssembly、モジュール形式の Worker、`DecompressionStream("gzip")` を使えるブラウザが必要です。ブラウザがローカルファイルを制限している場合は HTTP 配信を使ってください。

## ローカルで起動する

Python 版はリポジトリのルートで以下を実行し、[http://127.0.0.1:8765](http://127.0.0.1:8765) を開きます。

```sh
uv run --locked --no-dev python demo/server.py
```

| 実行環境 | 形態素解析 | 文書検索 |
| --- | --- | --- |
| WebAssembly | Python 版と共通の Rust 解析処理と Core 辞書 | `rs.compile()` と共通の直接照合。タイトルと本文を改行で連結して採点 |
| Python サーバー | ローカルサーバーの `rs.analyze()` | `rs.Index()` による Tantivy の索引検索 |

入力候補はブラウザ版では一致した語、Python 版では `index.suggest()` で取得します。文書頻度やフィールドの重みにより、両者のスコア・順位は異なる場合があります。

## 静的サイトをビルドする

Linux、Rust stable、uv、`patch` を使用します。リポジトリのルートで実行します。

```sh
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.130 --locked --bin wasm-bindgen
uv run --locked --no-dev python demo/build.py --standalone
python -m http.server 8765 --bind 127.0.0.1 --directory dist/playground
```

出力は `dist/playground/` と `dist/roughsearch-playground.html` です。静的サイトだけを作る場合は `--standalone` を省略できます。生成物は Git の管理外です。

`demo/build.py` はルートの Cargo.lock に記録された Sudachi.rs を `target/web/` へコピーし、外部プラグインの読み込みを無効化して 32 ビット用のハッシュ定数を補います。Python 版の依存元と Cargo のキャッシュは変更しません。辞書は SudachiDict Core 20260116 に固定し、ビルド時とブラウザで展開した後に SHA-256 を検証します。ライセンス情報は成果物に同梱します。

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

テストは一時 HTTP サーバーを起動し、例文の表示、モードごとの分割、自由入力、スコアに応じた濃淡、一致箇所の移動、モバイル表示、検索とページ送りを確認します。静的サイトは辞書読み込み後、単一 HTML はページ読み込み後にブラウザをオフラインにして検証します。
