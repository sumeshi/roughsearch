"""Download Aozora Bunko texts from the publisher, never from a mirror."""

import argparse
import csv
import hashlib
import io
import json
import re
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
BOOKS = json.loads((ROOT / "books.json").read_text(encoding="utf-8"))
ORIGIN = "https://www.aozora.gr.jp/cards/"
LIMIT = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url):
    request = Request(
        url,
        headers={
            "User-Agent": "Roughsearch/0.2 (+https://github.com/sumeshi/roughsearch)"
        },
    )
    with build_opener(NoRedirect).open(request, timeout=30) as response:
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT or response.geturl() != url:
            raise ValueError("unexpected publisher response")
        return data


def download(title):
    book = BOOKS[title]
    card = book["url"]
    match = re.fullmatch(re.escape(ORIGIN) + r"(\d{6})/card(\d+)\.html", card)
    if not match:
        raise ValueError("not an official Aozora card")
    author, work = match.groups()
    page = fetch(card).decode("ascii", errors="ignore")
    # Reconstruct the URL rather than following arbitrary links in the page.
    name = re.search(r"files/(" + work + r'_(?:ruby|txt)_\d+\.zip)["\']', page)
    if not name:
        raise ValueError(f"no text archive on {card}")
    url = f"{ORIGIN}{author}/files/{name[1]}"
    with ZipFile(io.BytesIO(fetch(url))) as archive:
        (member,) = [
            m for m in archive.infolist() if m.filename.lower().endswith(".txt")
        ]
        if member.file_size > LIMIT:
            raise ValueError("text too large")
        data = archive.read(member)
    print(title, url, "sha256", hashlib.sha256(data).hexdigest())
    text = data.decode("cp932").replace("\r\n", "\n").replace("\r", "\n")
    header = [s.strip() for s in text.splitlines()[:6]]
    if header[0] != title or book["author"] not in header:
        raise ValueError(f"unexpected title or author on {card}")
    main, sep, _ = text.rpartition("\n底本：")
    if not sep:
        raise ValueError("missing publication notes")
    parts = re.split(r"^-{10,}$", main, maxsplit=2, flags=re.MULTILINE)
    body = parts[-1] if len(parts) == 3 else main.split(book["author"], 1)[1]
    return re.sub(r"《[^》\n]*》|［＃[^］\n]*］|｜", "", body).strip("\n")


def verify_demo(check_search=False):
    with (ROOT / "documents.tsv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    if len(rows) != 100 or {t for t, _ in rows} != set(BOOKS):
        raise ValueError("unexpected sample list")
    for title in BOOKS:
        original = download(title)
        if check_search and title == "ポラーノの広場":
            import roughsearch as rs

            with rs.Index() as index:
                index.add_text(title, original, split="sentence", max_chars=500)
                for query, expected in [
                    ("いーは", "イーハトーヴォ"),
                    ("もりーお", "モリーオ"),
                    ("青いそら", "青いそら"),
                ]:
                    hits = index.search(query, limit=5, mode="auto", max_chars=1200)
                    if not any(
                        expected in h.content and original[h.start : h.end] == h.content
                        for h in hits
                    ):
                        raise ValueError(
                            f"full text search or citation mismatch: {query}"
                        )
                    print(query, "matched in official full text", len(hits))
        body = "".join(original.split())
        samples = [s for t, s in rows if t == title]
        if len(samples) != 10:
            raise ValueError(title)
        for i, sample in enumerate(samples, 1):
            if not sample.strip() or "".join(sample.split()) not in body:
                raise ValueError(f"{title} excerpt {i} differs from the official text")
        time.sleep(1)
    print("Verified all 100 passages against the official texts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-search",
        action="store_true",
        help="Also test full-text retrieval with --verify-demo",
    )
    parser.add_argument("--verify-demo", action="store_true")
    parser.add_argument("--book", choices=BOOKS, default="ポラーノの広場")
    parser.add_argument("--query", default="いーは")
    parser.add_argument(
        "--save", type=Path, help="Write cleaned UTF-8 text to a new file"
    )
    args = parser.parse_args()
    if args.verify_demo:
        verify_demo(args.check_search)
        return
    import roughsearch as rs

    text = download(args.book)
    if args.save:
        with args.save.open("x", encoding="utf-8") as f:
            f.write(text)
    with rs.Index() as index:
        index.add_text(args.book, text, split="sentence", max_chars=500)
        for hit in index.search(args.query, limit=5, mode="auto", max_chars=1200):
            print(f"{hit.path} L{hit.line_start}–{hit.line_end}", hit.content.strip())


if __name__ == "__main__":
    main()
