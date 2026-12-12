from importlib.resources import files

import pytest

import roughsearch as rs


def test_morphology_without_an_index():
    text = "東京都で検索エンジンを作った。"
    assert rs.tokenize(text) == [
        "東京",
        "都",
        "で",
        "検索",
        "エンジン",
        "を",
        "作っ",
        "た",
        "。",
    ]
    assert rs.nouns(text) == ["東京都", "検索エンジン"]
    assert rs.nouns(text, mode="A") == ["東京", "都", "検索", "エンジン"]
    assert "".join(rs.tokenize(text, mode="B")) == text
    verb = rs.analyze(text)[6]
    assert isinstance(verb, rs.Token)
    assert (verb.surface, verb.lemma, verb.pos, verb.reading) == (
        "作っ",
        "作る",
        "動詞",
        "ツクッ",
    )
    assert rs.reading("認証") == "ニンショウ"
    assert rs.romaji("認証") == "ninshou"
    assert rs.romaji("作った。") == "tsukutta。"


def test_offsets_and_identifiers_are_consistent():
    text = "🍣  ＯＡｕｔｈ２で認証\nC++ Node.js ＨＴＴＰ／２"
    tokens = rs.analyze(text)
    for token in tokens:
        assert text[token.start : token.end] == token.surface
    assert [t.normalized for t in tokens if t.subpos == "識別子"] == [
        "oauth2",
        "c++",
        "node.js",
        "http/2",
    ]
    assert rs.romaji("C++ 認証\nOAuth2") == "C++ ninshou\nOAuth2"
    assert rs.reading("C++ 認証\nOAuth2") == "C++ ニンショウ\nOAuth2"
    assert rs.tokenize("") == [] and rs.nouns("  ") == []


def test_keywords_order_and_limits():
    assert rs.keywords("認証トークンを更新する方法を教えてください") == [
        "認証",
        "トークン",
        "更新",
    ]
    assert rs.keywords("how do I use Python and Ｐｙｔｈｏｎ with Rust", limit=1) == [
        "python"
    ]
    assert rs.keywords("認証 認証", limit=0) == []
    with pytest.raises(ValueError):
        rs.keywords("認証", limit=-1)
    with pytest.raises(ValueError):
        rs.analyze("東京", mode="X")
    with pytest.raises(ValueError):
        rs.Analyzer(dictionary="missing")


def test_long_input_preserves_codepoint_positions():
    text = ("検索をする。" * 2000) + "OAuth2"
    last = rs.analyze(text)[-1]
    assert (last.start, last.end) == (len(text) - 6, len(text))


def test_csv_dictionary_prioritizes_longest_and_persists_identity(tmp_path):
    custom = tmp_path / "terms.csv"
    custom.write_text("検索猫,ケンサクネコ\n検索猫X,サーチキャット\n", encoding="utf8")
    path = tmp_path / "data"
    with rs.Index(path, user_dict=custom) as index:
        assert index.analyzer.nouns("検索猫X") == ["検索猫X"]
        assert rs.reading("検索猫X", user_dict=custom) == "サーチキャット"
        index.add("cat", "検索猫Xを使う")
        assert index.search_ids("さーちきゃ") == ["cat"]
        assert index.suggest("saachi") == ["検索猫X"]
    with rs.Index(path, user_dict=custom, read_only=True) as index:
        assert index.search_ids("検索猫X") == ["cat"]
    with pytest.raises(ValueError, match="dictionary"):
        rs.Index(path)
    custom.write_text("検索猫X,ケンサクネコ\n", encoding="utf8")
    with pytest.raises(ValueError, match="dictionary"):
        rs.Index(path, user_dict=custom)


@pytest.mark.parametrize(
    "data", ["", "only_one_column", "猫,cat", "猫,ネコ\n猫,ネコ", ",ネコ"]
)
def test_reject_bad_csv(tmp_path, data):
    user = tmp_path / "custom.csv"
    user.write_text(data, encoding="utf8")
    with pytest.raises(ValueError):
        rs.Analyzer(user_dict=user)


def test_compiled_sudachi_dictionary(tmp_path):
    from sudachipy import sudachipy

    system = files("sudachidict_core") / "resources" / "system.dic"
    user = tmp_path / "terms.dic"
    entry = "猫乃検索,8,8,-32768,猫乃検索,名詞,普通名詞,一般,*,*,*,ネコノサーチ,猫乃検索,*,A,*,*,*,*\n"
    sudachipy.build_user_dic(str(system), [entry.encode()], user)
    with rs.Index(user_dict=user) as index:
        assert index.analyzer.reading("猫乃検索") == "ネコノサーチ"
        index.add(1, "猫乃検索")
        assert index.search_ids("ねこのさーち") == [1]


def test_dictionary_choice(tmp_path):
    pytest.importorskip("sudachidict_full")
    assert rs.nouns("関西国際空港", dictionary="full") == ["関西国際空港"]
    with rs.Index(tmp_path, dictionary="full") as index:
        index.add(1, "認証")
    with pytest.raises(ValueError, match="dictionary"):
        rs.Index(tmp_path, read_only=True)


def test_small_dictionary_can_index_and_reopen(tmp_path):
    pytest.importorskip("sudachidict_small")
    with rs.Index(tmp_path, dictionary="small") as index:
        assert index.analyzer.nouns("東京都") == ["東京", "都"]
        index.add(1, "OAuth認証")
    with rs.Index(tmp_path, dictionary="small", read_only=True) as index:
        assert index.search_ids("oauth nin") == [1]


def test_kana_user_entry_reading_overrides_default(tmp_path):
    path = tmp_path / "user.csv"
    path.write_text("りんご,アップル\n", encoding="utf8")
    with rs.Index(user_dict=path) as index:
        index.add(1, "りんご")
        assert index.analyzer.reading("りんご") == "アップル"
        assert index.search_ids("あっぷる") == [1]
        assert index.suggest("あっぷ") == ["りんご"]


def test_automatic_dictionary_is_explicitly_overridable(monkeypatch):
    from roughsearch import analysis

    assert rs.Analyzer()._native is rs.Analyzer(dictionary="core")._native
    monkeypatch.setattr(
        analysis, "find_spec", lambda name: name == "sudachidict_small" or None
    )
    assert analysis._resolve("auto") == "small"
    assert analysis._resolve("full") == "full"
    monkeypatch.setattr(analysis, "find_spec", lambda _: None)
    with pytest.raises(ImportError, match="roughsearch.*core"):
        rs.Analyzer()
