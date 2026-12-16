"""Exercise the built demo in a headless browser, including network-free input."""

import itertools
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
    brand = page.get_by_role("link", name="roughsearch ホーム")
    expect(brand).to_be_visible()
    brand.locator("image").evaluate("image => image.decode()")
    modes = page.locator(".modes button")
    rows = page.locator("#rows")
    tokens = rows.locator(".token")
    expect(tokens).to_have_count(139)
    expect(page.get_by_role("searchbox")).to_have_count(1)
    expect(page.locator("nav a")).to_have_text("GitHub")
    expect(page.locator("dialog, nav button, #python")).to_have_count(0)
    total = page.locator("#total")
    hits = page.locator(".hit")
    expect(total).to_have_text("100")
    expect(hits).to_have_count(10)
    assert len(set(hits.locator(".label").all_text_contents())) == 10
    page.locator("#next").click()
    expect(page.locator("#range")).to_have_text("11–20 / 100")
    page.locator("#prev").click()
    expect(page.locator("#range")).to_have_text("1–10 / 100")
    example = page.input_value("#sentence")
    assert example.startswith("あのイーハトーヴォ") and "\n　また" in example
    expect(page.locator("#length")).to_have_text("259")
    for i, count in enumerate((139, 137, 137)):
        modes.nth(i).click()
        expect(page.locator("#count")).to_have_text(str(count))
        assert tokens.all_text_contents() == rs.tokenize(example, mode="ABC"[i])
        assert rows.text_content() == example
    colors = tokens.evaluate_all(
        "els => els.map(t => getComputedStyle(t).backgroundColor)"
    )
    assert all(a != b for a, b in itertools.pairwise(colors))
    assert tokens.first.evaluate("t => getComputedStyle(t).display") == "inline"
    tokens.first.focus()
    page.keyboard.press("ArrowRight")
    expect(tokens.nth(1)).to_be_focused()
    expect(page.locator("#inspect")).to_contain_text("イーハトーヴォ")
    page.keyboard.press("ArrowLeft")
    expect(tokens.first).to_be_focused()
    tokens.nth(1).hover()
    expect(page.locator("#inspect")).to_contain_text("[2:9]")
    page.keyboard.press("Escape")
    expect(page.locator("#inspect")).to_be_hidden()
    page.select_option("#presets", label="地名")
    expect(tokens.first).to_have_text("関西国際空港")
    page.select_option("#presets", label="ポラーノの広場")
    assert rows.text_content() == example
    for width in (320, 390, 768, 1024, 1360):
        page.set_viewport_size({"width": width, "height": 850})
        assert page.locator("#examples").evaluate("el => el.offsetHeight < 45")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
            width
        )
    matches = rows.locator(".match")
    count = page.locator("#find-count")
    opacity = "els => els.map(t => Number(getComputedStyle(t).opacity))"
    page.locator("#examples button", has_text="青").click()
    expect(count).to_have_text("2 件")
    expect(total).to_have_text("10")
    expect(page.locator("#doc-count")).to_have_text("10 件")
    expect(hits).to_have_count(5)
    expect(page.locator("#search")).to_be_visible()
    expect(rows).to_be_visible()
    page.select_option("#author", "宮沢賢治")
    expect(total).to_have_text("3")
    expect(hits).to_have_count(3)
    assert all(
        t == "ポラーノの広場" for t in hits.locator("strong").all_text_contents()
    )
    expect(page.locator("#hit-source")).to_have_attribute(
        "href", "https://www.aozora.gr.jp/cards/000081/card1935.html"
    )
    assert matches.all_text_contents() == ["青", "青い"]
    exact, prefix = matches.evaluate_all(opacity)
    assert exact == 1 and exact > prefix > tokens.first.evaluate_all(opacity)[0] > 0
    assert page.locator("#weights b").all_text_contents() == ["16", "8"]
    matches.last.hover()
    expect(page.locator("#inspect")).to_contain_text("前方一致 · 8")
    page.press("#query", "Enter")
    expect(rows.locator(".selected-match")).to_have_text("青")
    page.press("#query", "Shift+Enter")
    expect(rows.locator(".selected-match")).to_have_text("青い")
    page.fill("#query", "モリ")
    expect(total).to_have_text("2")
    assert matches.all_text_contents() == ["森", "モリーオ"]
    reading, other_prefix = matches.evaluate_all(opacity)
    assert reading < other_prefix == prefix
    page.press("#query", "Escape")
    assert set(tokens.evaluate_all(opacity)) == {1}
    expect(total).to_have_text("100")
    page.locator("#examples button", has_text="れもん").click()
    expect(total).to_have_text("3")
    expect(count).to_have_text("0 件")
    expect(hits.first.locator("strong")).to_have_text("檸檬")
    expect(hits.first.locator("mark").first).to_have_text("檸檬")
    passage = hits.first.locator(".excerpt").inner_text()
    page.locator("#open-document").click()
    expect(page.locator("#sentence")).to_have_value(passage)
    expect(page.locator("#source")).to_have_attribute(
        "href", "https://www.aozora.gr.jp/cards/000074/card424.html"
    )
    expect(matches.first).to_have_text("檸檬")
    page.locator("#restore").click()
    expect(page.locator("#sentence")).to_have_value(example)
    page.fill("#query", "花")
    expect(total).to_have_text("11")
    page.locator("#next").click()
    expect(page.locator("#range")).to_have_text("6–10 / 11")
    page.locator("#next").click()
    expect(page.locator("#range")).to_have_text("11–11 / 11")
    expect(page.locator("#next")).to_be_disabled()
    page.press("#query", "Escape")
    expect(total).to_have_text("100")
    # Pause long enough for ordinary debounce timers to fire. An IME syllable
    # must not start the Wasm worker or a dictionary download in either input.
    for selector, committed in [("#sentence", example), ("#query", "ねこ")]:
        page.locator(selector).evaluate("""el => {
          el.dispatchEvent(new CompositionEvent("compositionstart"));
          el.value = "未確定の入力";
          el.dispatchEvent(new InputEvent("input", {isComposing:true}));
        }""")
        page.wait_for_timeout(850)
        assert not page.workers
        page.locator(selector).evaluate(
            """(el, text) => {
          el.value = text;
          el.dispatchEvent(new CompositionEvent("compositionend"));
        }""",
            committed,
        )
    expect(total).to_have_text("8")
    for q in ("ね", "ne", "neko"):
        page.fill("#query", q)
        expect(page.locator("#search")).not_to_have_attribute("aria-busy", "true")
    expect(total).to_have_text("8")
    page.press("#query", "Escape")
    expect(total).to_have_text("100")
    assert not page.workers
    assert not any(".bin" in r or ".wasm" in r for r in requests)
    if standalone:
        assert [r for r in requests if r.startswith("http")] == [url]
        context.set_offline(True)

    # A sentence outside the shipped examples must invoke the Wasm engine.
    text = "🍣 今日、東京都で Python と検索エンジンを試した。"
    page.fill("#sentence", text)
    expect(page.locator("#engine")).to_have_text("WebAssembly で実行中", timeout=60000)
    expect(rows).to_contain_text("Python")
    if not standalone:
        assert any(r.endswith(".wasm") for r in requests)
        assert any(r.endswith(".bin") for r in requests)
        context.set_offline(True)

    for i, mode in enumerate(("A", "B", "C")):
        modes.nth(i).click()
        assert tokens.all_text_contents() == rs.tokenize(text, mode=mode)
        assert rows.text_content() == text
    page.select_option("#color-by", "pos")
    page.locator("#legend button", has_text="識別子").click()
    expect(rows.locator(".dim")).not_to_have_count(0)
    expect(rows.locator(".dim", has_text="Python")).to_have_count(0)
    page.select_option("#color-by", "token")
    expect(page.locator("#legend")).to_be_hidden()
    page.locator('[data-label="reading"]').click()
    word = rows.locator(".token", has_text="ケンサクエンジン")
    word.click()
    start = text.index("検索エンジン")
    expect(page.locator("#inspect")).to_contain_text(f"[{start}:{start + 6}]")
    page.locator('[data-label="romaji"]').click()
    expect(rows).to_contain_text("kensakuenjin")
    page.locator('[data-label="surface"]').click()
    long_text = "  <b>🍣</b>\n" + (example + "\n") * 8
    page.fill("#sentence", long_text)
    expect(tokens).to_have_count(len(rs.tokenize(long_text, mode="C")))
    assert rows.text_content() == long_text
    assert not rows.locator("b").count()
    assert tokens.all_text_contents() == rs.tokenize(long_text, mode="C")
    # Match by source offsets across multiple tokens, not by displayed label.
    page.fill("#query", "ごがつ")
    expect(count).to_have_text("8 件")
    assert matches.all_text_contents() == ["五", "月"] * 8
    assert set(matches.evaluate_all(opacity)) == {reading}
    page.locator('[data-label="reading"]').click()
    modes.first.click()
    expect(matches).to_have_count(16)
    page.locator('[data-label="surface"]').click()
    page.fill("#query", "イーハトーヴォ イー")
    expect(count).to_have_text("16 件")
    assert matches.all_text_contents() == ["イーハトーヴォ"] * 16
    assert set(matches.evaluate_all(opacity)) == {exact}
    page.fill("#sentence", "🍣 認証トークンを更新")
    expect(count).to_have_text("0 件")
    page.fill("#query", "証ト")
    expect(count).to_have_text("1 件")
    assert matches.all_text_contents() == ["認証", "トークン"]
    assert 0 < matches.first.evaluate_all(opacity)[0] < reading
    page.fill("#sentence", "ログインAPIと認証と承認")
    page.fill("#query", "ログインAPI")
    expect(count).to_have_text("2 件")
    expect(matches).to_have_text(["ログイン", "API"])
    page.fill("#query", "認")
    expect(count).to_have_text("2 件")
    expect(matches).to_have_text(["認証", "承認"])
    strong, weak = matches.evaluate_all(opacity)
    assert strong > weak > 0
    page.locator("#clear").click()
    expect(page.locator("#weights")).to_be_hidden()
    assert set(tokens.evaluate_all(opacity)) == {1}
    page.fill("#sentence", "a" * 20_001)
    expect(rows).to_contain_text("20,000")
    expect(tokens).to_have_count(0)
    page.locator("#erase").click()
    expect(page.locator("#count")).to_have_text("0")
    expect(rows).to_be_empty()
    page.fill("#sentence", "すもももももももものうち")
    expect(tokens.first).to_have_text("すもも")

    original = "🍣 猫の町を歩く"
    page.fill("#sentence", original)
    page.fill("#query", "猫 町")
    expect(total).to_have_text("3")
    expect(matches).to_have_text(["猫", "町"])
    hits.last.click()
    preview = hits.last.locator(".excerpt").inner_text()
    page.locator("#open-document").click()
    expect(page.locator("#sentence")).to_have_value(preview)
    expect(rows).to_have_text(preview)
    page.locator("#restore").click()
    expect(page.locator("#sentence")).to_have_value(original)
    expect(page.locator("#query")).to_have_value("猫 町")
    expect(matches).to_have_text(["猫", "町"])

    page.fill("#sentence", "レモンを一つ買った。")
    page.fill("#query", "レモソ")
    expect(count).to_have_text("0 件")
    expect(total).to_have_text("0")
    page.locator(".check").click()
    expect(matches).to_have_text("レモン")
    expect(total).to_have_text("3")
    page.select_option("#mode", "phrase")
    expect(page.locator("#fuzzy")).to_be_disabled()
    expect(count).to_have_text("0 件")
    expect(total).to_have_text("0")
    page.select_option("#mode", "prefix")
    for q, term in [
        ("ぶどう", "葡萄"),
        ("ねk", "猫"),
        ("remon", "檸檬"),
    ]:
        page.fill("#query", q)
        expect(page.locator("#search")).not_to_have_attribute("aria-busy", "true")
        hit = page.locator(".hit").first
        expect(hit).to_contain_text(term)
        text = hit.locator(".excerpt").inner_text()
        assert (
            abs(float(hit.locator(".score").inner_text()) - rs.score(q, text)) < 0.006
        )
    brand.click()
    expect(page.locator("#tokens")).to_be_visible()
    assert not any(
        "/analyze" in r or "/find?" in r or "/search?" in r for r in requests
    )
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
