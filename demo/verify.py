"""Exercise the built demo in a headless browser, including network-free input."""

import shutil
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import Browser, expect, sync_playwright

import roughsearch as rs

DIST = Path(__file__).resolve().parents[1] / "dist"


def check(browser: Browser, url: str, standalone: bool) -> None:
    context = browser.new_context(
        locale="ja-JP", viewport={"width": 1280, "height": 900}
    )
    requests: list[str] = []
    errors: list[str] = []
    context.on("request", lambda r: requests.append(r.url))
    page = context.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    modes = page.locator(".mode-row")
    expect(modes).to_have_count(3)
    assert [m.locator(".token").count() for m in modes.all()] == [9, 8, 7]
    page.locator("#presets button", has_text="地名").click()
    expect(modes.last.locator(".token").first).to_contain_text("関西国際空港")
    assert not any(".bin" in r or ".wasm" in r for r in requests)
    if standalone:
        assert [r for r in requests if r.startswith("http")] == [url]
        context.set_offline(True)

    # A sentence outside the shipped examples must invoke the Wasm engine.
    text = "🍣 今日、東京都で Python と検索エンジンを試した。"
    page.fill("#sentence", text)
    expect(page.locator("#engine")).to_have_text("WebAssembly で実行中", timeout=60000)
    expect(modes.first).to_contain_text("Python")
    if not standalone:
        assert any(r.endswith(".wasm") for r in requests)
        assert any(r.endswith(".bin") for r in requests)
        context.set_offline(True)

    for i, mode in enumerate(("A", "B", "C")):
        assert modes.nth(i).locator(".token strong").all_text_contents() == rs.tokenize(
            text, mode=mode
        )
    page.locator("#color-by").select_option("mode")
    assert (
        len(
            set(
                row.locator(".token").first.get_attribute("class")
                for row in modes.all()
            )
        )
        == 3
    )
    page.locator("#legend button").first.click()
    expect(modes.last.locator(".token").first).to_have_class("token violet dim")
    page.locator("#color-by").select_option("pos")
    page.locator('[data-label="reading"]').click()
    word = modes.last.locator(".token", has_text="検索エンジン")
    expect(word).to_contain_text("ケンサクエンジン")
    word.click()
    start = text.index("検索エンジン")
    expect(page.locator("#inspect")).to_contain_text(f"[{start}:{start + 6}]")
    page.locator('[data-label="romaji"]').click()
    expect(word).to_contain_text("kensakuenjin")
    page.fill("#sentence", "すもももももももものうち")
    expect(modes.first.locator(".token strong").first).to_have_text("すもも")
    for width in (320, 390, 768, 1024, 1360):
        page.set_viewport_size({"width": width, "height": 850})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            width
        )

    page.locator('.tabs a[href="#search"]').click()
    expect(page.locator(".hit")).to_have_count(5)
    page.locator("#next").click()
    expect(page.locator("#range")).to_contain_text("6–")
    for q, term in [
        ("さとうたろう", "佐藤太郎"),
        ("にんsh", "認証"),
        ("tokyo", "東京"),
    ]:
        page.fill("#query", q)
        expect(page.locator("#python")).to_contain_text(q)
        hit = page.locator(".hit").first
        expect(hit).to_contain_text(term)
        text = (
            hit.locator("strong").inner_text()
            + "\n"
            + hit.locator(".excerpt").inner_text()
        )
        assert (
            abs(float(hit.locator(".score").inner_text()) - rs.score(q, text)) < 0.006
        )
    assert not any("/analyze?" in r or "/search?" in r for r in requests)
    assert not errors, errors
    context.close()
    print("Verified", url)


def main() -> None:
    handler = partial(SimpleHTTPRequestHandler, directory=str(DIST))
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), handler) as server,
        sync_playwright() as p,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        browser = p.chromium.launch(
            executable_path=shutil.which("chromium") or shutil.which("google-chrome")
        )
        root = f"http://127.0.0.1:{server.server_port}"
        check(browser, root + "/playground/", False)
        check(browser, root + "/roughsearch-playground.html", True)
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    main()
