"""Compare direct, compiled and one-off calls on the same ten short lines."""

from statistics import median
from timeit import repeat

import roughsearch as rs


def main() -> None:
    lines = [
        "OAuth2の認証について",
        "Python の設定",
        "接続先を変更",
        "認証コードの再送信",
        "二段階認証の手順",
    ] * 2
    query = "にんしょう"
    matcher = rs.compile(query)
    cases = {
        "rs.match": lambda: [line for line in lines if rs.match(query, line)],
        "compiled.match": lambda: list(filter(matcher.match, lines)),
        "rs.search": lambda: rs.search(query, lines),
    }
    for name, search in cases.items():
        assert sorted(search()) == sorted(cases["rs.match"]())
        samples = repeat(search, number=20, repeat=7)
        print(f"{name:16} {median(samples) * 1000 / 20:.3f} ms for {len(lines)} lines")


if __name__ == "__main__":
    main()
