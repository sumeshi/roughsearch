"""Build a self-contained, static browser demo from the pinned Rust and dictionary sources."""

import gzip
import hashlib
import json
import shutil
import subprocess
from dataclasses import astuple
from importlib import metadata, resources
from pathlib import Path

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parent
WASM = DEMO / "wasm"
TARGET = ROOT / "target" / "web"
SITE = ROOT / "dist" / "playground"
TRIPLE = "wasm32-unknown-unknown"


def prepare_sudachi() -> Path:
    # Use exactly the native package's locked revision. Leave the Cargo
    # checkout and native build untouched by the browser-only patch.
    packages = json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--format-version=1",
                "--locked",
                "--filter-platform",
                TRIPLE,
            ],
            cwd=ROOT,
        )
    )["packages"]
    sudachi = next(p for p in packages if p["name"] == "sudachi")
    source = Path(sudachi["manifest_path"]).parents[1]
    vendor = TARGET / "sudachi.rs"
    stamp = vendor / ".roughsearch-revision"
    revision = (
        sudachi["source"]
        + hashlib.sha256((WASM / "sudachi-web.patch").read_bytes()).hexdigest()
    )
    if stamp.exists() and stamp.read_text() == revision:
        return vendor
    # Revisions can move modules between foo.rs and foo/mod.rs.
    if vendor.exists():
        shutil.rmtree(vendor)
    shutil.copytree(
        source,
        vendor,
        ignore=shutil.ignore_patterns(".git", "target", "*.py", "__pycache__"),
    )
    subprocess.run(
        ["patch", "--batch", "-s", "-p1", "-i", str(WASM / "sudachi-web.patch")],
        cwd=vendor,
        check=True,
    )
    stamp.write_text(revision)
    return vendor


def dictionary_files() -> list[dict]:
    # Each block is a separate gzip member and can be cached independently.
    # A .bin suffix keeps static hosts from applying Content-Encoding: gzip.
    version = metadata.version("sudachidict-core")
    if version != "20261015":
        raise RuntimeError("Use the locked SudachiDict Core 20261015 for this build.")
    entries = []
    digest = hashlib.sha256()
    with (resources.files("sudachidict_core") / "resources/system.dic").open(
        "rb"
    ) as dictionary:
        while chunk := dictionary.read(16 * 1024 * 1024):
            digest.update(chunk)
            name = f"core-{hashlib.sha256(chunk).hexdigest()[:16]}.bin"
            path = SITE / "engine" / name
            if not path.exists():
                path.write_bytes(gzip.compress(chunk, compresslevel=6, mtime=0))
            entries.append({"file": name, "size": path.stat().st_size})
    if digest.hexdigest() != (WASM / "dictionary.sha256").read_text().strip():
        raise RuntimeError("Unexpected dictionary checksum.")
    return entries


def build_engine() -> None:
    source = prepare_sudachi()
    subprocess.run(
        [
            "cargo",
            "build",
            "--locked",
            "--release",
            "--target",
            TRIPLE,
            "--target-dir",
            str(TARGET),
        ],
        cwd=WASM,
        check=True,
    )
    engine = SITE / "engine"
    engine.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "wasm-bindgen",
            "--target",
            "web",
            "--no-typescript",
            "--out-dir",
            str(engine),
            "--out-name",
            "roughsearch",
            str(TARGET / TRIPLE / "release/roughsearch_web.wasm"),
        ],
        check=True,
    )
    shutil.copyfile(source / "LICENSE", SITE / "Apache-2.0.txt")
    shutil.copyfile(ROOT / "LICENSE", SITE / "LICENSE.txt")


def document_examples(documents: list, query: str) -> list:
    """Precompute the same direct matches as worker.js for the instant examples."""
    import roughsearch as rs

    matcher = rs.compile(query)
    results = []
    for i, (_, _, text) in enumerate(documents):
        score = matcher.score(text)
        if score:
            matches = matcher.matches(text)
            term = matches[0].text if matches else ""
            results.append(
                (
                    i,
                    score,
                    [astuple(m) for m in matches],
                    rs.reading(term),
                    rs.romaji(term),
                )
            )
    return results


def build_site() -> None:
    from server import analyze, find_matches, runtime

    data = runtime()
    data["dictionary"] = dictionary_files()
    data["passageTokens"] = [analyze(body) for _, _, body in data["documents"]]
    # Keep the first keystrokes of examples offline too, even without an IME.
    instant = {
        term[:n]
        for term in [*data["queries"], "neko", "remon", "sora", "mori"]
        for n in range(1, len(term) + 1)
    }
    for example in data["examples"]:
        for query in sorted(instant.difference(example["matches"])):
            example["matches"][query] = find_matches(example["text"], query)
    data["documentExamples"] = {
        query: document_examples(data["documents"], query) for query in sorted(instant)
    }
    for name in [
        "index.html",
        "_headers",
        "style.css",
        "tokens.css",
        "roughsearch.svg",
        "app.js",
        "tokens.js",
        "worker.js",
    ]:
        shutil.copyfile(DEMO / name, SITE / name)
    (SITE / "runtime.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"Built {SITE} with {sum(item['size'] for item in data['dictionary']) / 2**20:.1f} MiB of compressed dictionary data."
    )


def write_licenses() -> None:
    from server import BOOKS

    lines = [
        "Roughsearch browser demo",
        (ROOT / "LICENSE").read_text(),
        "小説の抜粋（青空文庫）",
        "日本で著作権の保護期間が満了した作品から各 10 か所を抜粋し、ルビ、注記と行頭の字下げを除きました。",
        (
            "書誌情報は青空文庫の作家別作品一覧と各作品ファイルから抜粋・整形しました。\n"
            "https://www.aozora.gr.jp/guide/kijyunn.html\n"
            "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/"
        ),
        *(
            "\n".join([f"{book['author']}『{title}』", book["url"], *book["credits"]])
            for title, book in BOOKS.items()
        ),
        "Sudachi.rs 0.7.0 and SudachiDict Core 20261015, Works Applications Co., Ltd.",
        "The browser build uses only bundled plugins and enables 32-bit hashing.",
        "https://github.com/WorksApplications/sudachi.rs",
        "https://github.com/WorksApplications/SudachiDict",
        (SITE / "Apache-2.0.txt").read_text(),
    ]
    crates = json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--locked",
                "--format-version=1",
                "--filter-platform",
                TRIPLE,
            ],
            cwd=WASM,
        )
    )["packages"]
    for crate in crates:
        if crate["name"] in ("roughsearch-web", "sudachi"):
            continue
        lines.append(
            f"{crate['name']} {crate['version']} · {crate['license']} · {crate['repository'] or ''}"
        )
        folder = Path(crate["manifest_path"]).parent
        for license_file in sorted(folder.glob("LICENSE*")):
            if license_file.is_file() and "APACHE" not in license_file.name.upper():
                lines.append(license_file.read_text(encoding="utf-8", errors="replace"))
    (SITE / "licenses.txt").write_text("\n\n".join(lines), encoding="utf-8")


def standalone() -> None:
    """Pack all assets into one local file that works with file:// and no server."""
    import base64
    from html import escape

    def encode(data: bytes) -> str:
        return base64.b64encode(data).decode("ascii")

    def read(name: str) -> str:
        return (SITE / name).read_text(encoding="utf-8")

    logo = "data:image/svg+xml;base64," + encode(
        (SITE / "roughsearch.svg").read_bytes()
    )
    page = read("index.html").replace('href="roughsearch.svg"', f'href="{logo}"')
    for sheet in ["style.css", "tokens.css"]:
        css = read(sheet)
        page = page.replace(
            f'<link rel="stylesheet" href="{sheet}">', f"<style>{css}</style>"
        )
    scripts = ["app.js", "tokens.js"]
    for script in scripts:
        page = page.replace(f'<script defer src="{script}"></script>', "")
    bindings = "data:text/javascript;base64," + encode(
        (SITE / "engine/roughsearch.js").read_bytes()
    )
    worker = read("worker.js").replace("./engine/roughsearch.js", bindings)
    target = SITE.parent / "roughsearch-playground.html"
    with target.open("w", encoding="utf-8") as out:
        out.write(page.split("</body>")[0])
        manifest = read("runtime.json").replace("<", r"\u003c")
        out.write(
            f'<script type="application/json" id="packed-runtime">{manifest}</script>'
        )
        out.write(f'<div hidden id="legal">{escape(read("licenses.txt"))}</div>')

        def asset(name: str, content: bytes) -> None:
            out.write(f'<script type="application/octet-stream" id="{name}">')
            out.write(encode(content))
            out.write("</script>\n")

        asset("packed-worker", worker.encode())
        asset("packed-wasm", (SITE / "engine/roughsearch_bg.wasm").read_bytes())
        for block in json.loads(manifest)["dictionary"]:
            asset(block["file"], (SITE / "engine" / block["file"]).read_bytes())
        for script in scripts:
            out.write(f"<script>{read(script)}</script>\n")
        out.write("</body></html>\n")
    print(f"Packed {target} ({target.stat().st_size / 2**20:.1f} MiB)")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--standalone", action="store_true", help="also build an offline HTML file"
    )
    args = parser.parse_args()
    build_engine()
    build_site()
    write_licenses()
    if args.standalone:
        standalone()
