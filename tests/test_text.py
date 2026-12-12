import roughsearch as rs


def test_transformations():
    assert rs.normalize("Ｐｙｔｈｏｎ ｺｰﾋｰ") == "python コーヒー"
    assert rs.hiragana("東京都") == "とうきょうと"
    assert rs.katakana("とうきょうと") == "トウキョウト"
    assert rs.hiragana("Python 3.13 東京。") == "Python 3.13 とうきょう。"
    assert rs.lemmas("昨日食べました") == ["昨日", "食べる"]
    assert rs.sentences("今日は晴れ。明日は雨。") == ["今日は晴れ。", "明日は雨。"]
    assert rs.sentences("「本当！？」\nPython 3.13. Next?  末尾") == [
        "「本当！？」",
        "Python 3.13.",
        "Next?",
        "末尾",
    ]
    assert rs.sentences("") == []


def test_furigana_and_similarity():
    assert (
        rs.furigana("東京都に住んでいます")
        == "<ruby>東京都<rt>とうきょうと</rt></ruby>に<ruby>住<rt>す</rt></ruby>んでいます"
    )
    assert (
        rs.furigana("<b>東京</b> &")
        == "&lt;b&gt;<ruby>東京<rt>とうきょう</rt></ruby>&lt;/b&gt; &amp;"
    )
    assert rs.similarity("株式会社山田商店", "山田商店株式会社") == 1.0
    assert rs.similarity("Python", "Ｐｙｔｈｏｎ") == 1.0
    assert 0 < rs.similarity("Python API", "REST API") < 1
    assert rs.similarity("", "") == rs.similarity("東京", "京都") == 0
