import pytest

import roughsearch as rs


def test_extract_canonical_names_and_offsets():
    entities = {
        "Python": ["python", "パイソン"],
        "Rust": "ラスト",
        "Coffee": ["コーヒー"],
    }
    text = "🍣 ｺｰﾋｰとＰＹＴＨＯＮ、ぱいそんとラスト"
    assert rs.extract(text, entities) == ["Coffee", "Python", "Rust"]
    extractor = rs.Extractor(entities)
    matches = extractor.matches(text)
    assert [(m.term, m.text) for m in matches] == [
        ("Coffee", "ｺｰﾋｰ"),
        ("Python", "ＰＹＴＨＯＮ"),
        ("Python", "ぱいそん"),
        ("Rust", "ラスト"),
    ]
    assert matches[0].start == 2
    assert all(text[m.start : m.end] == m.text and m.kind == "exact" for m in matches)
    assert extractor.extract("RustとPython") == ["Rust", "Python"]
    assert rs.extract("ＰＹＴＨＯＮ", entities, variants=False) == []


def test_leftmost_longest_whole_token_sequences():
    entities = {
        "東京": [],
        "東京大学": [],
        "大学": [],
        "Py": [],
        "C": [],
        "New York": [],
    }
    assert rs.extract("東京大学と東京、Python C++ ＮＥＷ　ＹＯＲＫ", entities) == [
        "東京大学",
        "東京",
        "New York",
    ]
    assert rs.extract("Node.js Python3 C++", {"Node": [], "Python": [], "C": []}) == []
    assert rs.extract("東京", {}) == []
    assert rs.extract("", entities) == []


def test_readings_are_opt_in_and_conflicts_are_skipped():
    assert rs.extract("とうきょう", {"東京": []}) == []
    extractor = rs.Extractor({"東京": [], "佐藤": [], "砂糖": []}, readings=True)
    (match,) = extractor.matches("とうきょう")
    assert (match.term, match.text, match.kind) == ("東京", "とうきょう", "reading")
    assert extractor.extract("サトウ") == []
    assert extractor.extract("砂糖と佐藤") == ["砂糖", "佐藤"]
    # A spelling has priority over another entry's reading.
    assert rs.extract("サトウ", {"佐藤": [], "サトウ": []}, readings=True) == ["サトウ"]


def test_user_dictionary_is_used_for_reading_and_token_boundaries(tmp_path):
    path = tmp_path / "terms.csv"
    path.write_text("青空研究所,アオゾララボ\n", encoding="utf-8")
    assert rs.extract(
        "青空研究所", {"アオゾララボ": []}, readings=True, user_dict=path
    ) == ["アオゾララボ"]
    assert rs.replace("青空研究所", {"青空": "晴天"}, user_dict=path) == "青空研究所"


def test_replacement_is_non_recursive_and_preserves_unmatched_text():
    assert rs.replace("🍣 A  B\n<b>A</b>", {"A": "B", "B": "C"}) == "🍣 B  C\n<b>B</b>"
    assert (
        rs.replace("東京大学の東京", {"東京": "都内", "東京大学": "東大"})
        == "東大の都内"
    )
    assert rs.replace("Ａ A API A", {"A": ""}) == "Ａ  API "
    assert (
        rs.replace(
            "パイソンとＧｉｔＨｕｂ",
            {"パイソン": "Python", "github": "GitHub"},
            variants=True,
        )
        == "PythonとGitHub"
    )
    assert (
        rs.replace(
            "とうきょうで食べた", {"東京": "京都", "食べる": "飲む"}, variants=True
        )
        == "とうきょうで食べた"
    )
    assert rs.replace("そのまま", {}) == "そのまま"


def test_invalid_and_ambiguous_dictionaries():
    for bad in [
        {"": []},
        {"Python": [""]},
        {" 東京": []},
        {"Python": ["py"], "Rust": ["ＰＹ"]},
    ]:
        with pytest.raises(ValueError):
            rs.Extractor(bad)
    for invalid in [[], {1: []}, {"A": None}, {"A": [42]}]:
        with pytest.raises(TypeError):
            rs.Extractor(invalid)
    with pytest.raises(TypeError):
        rs.replace("text", {"x": 5})
    with pytest.raises(ValueError, match="ambiguous"):
        rs.replace("text", {"a": "b", "A": "c"}, variants=True)
