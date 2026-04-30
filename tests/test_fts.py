import pytest

pytest.importorskip("duckdb")

from roughsearch import Client


def test_fts_search_roundtrip(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="ja", create=True) as rs:
        rs.add(
            "doc-1",
            title="イーハトーヴォ",
            body="あのイーハトーヴォのすきとおった風、夏でも底に冷たさをもつ青いそら、うつくしい森で飾られたモリーオ市、郊外のぎらぎらひかる草の波。\n　またそのなかでいっしょになったたくさんのひとたち、ファゼーロとロザーロ、羊飼のミーロや、顔の赤いこどもたち、地主のテーモ、山猫博士のボーガント・デストゥパーゴなど、いまこの暗い巨きな石の建物のなかで考えていると、みんなむかし風のなつかしい青い幻燈のように思われます。",
            metadata={"tags": ["literature"]},
        )
        rs.reindex()
        result = rs.search("ボーガント")
    assert result.total == 1
    assert result.hits[0].id == "doc-1"


def test_soft_deleted_documents_are_filtered_from_fts(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="en", create=True) as rs:
        rs.add("doc-1", title="Guide", body="search api")
        rs.reindex()
        rs.delete("doc-1")
        rs.reindex()
        result = rs.search("search")
    assert result.total == 0


def test_search_total_counts_all_hits_before_pagination(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="en", create=True) as rs:
        for idx in range(3):
            rs.add(str(idx), title=f"Doc {idx}", body="common token")
        rs.reindex()
        result = rs.search("common", limit=1, offset=1)
    assert result.total == 3
    assert len(result.hits) == 1


def test_search_can_include_body_when_requested(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="en", create=True) as rs:
        rs.add("doc-1", title="Guide", body="search api")
        rs.reindex()
        result = rs.search("search", include_body=True)
    assert result.total == 1
    assert result.hits[0].body == "search api"


def test_japanese_search_matches_kanji_alias_and_kana_query(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="ja", create=True) as rs:
        rs.add("doc-1", title="題名", body="女性")
        rs.reindex()
        result_kanji = rs.search("女", language="ja")
        result_kana = rs.search("おんな", language="ja")
    assert result_kanji.total == 1
    assert result_kana.total == 1


def test_reanalyze_updates_existing_search_tokens(tmp_path):
    pytest.importorskip("sudachipy")
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="ja", create=True) as rs:
        rs.add("doc-1", title="題名", body="印度")
        rs.reanalyze()
        result = rs.search("indo", language="ja")
    assert result.total == 1


def test_search_with_source_filter_does_not_drop_matches_beyond_default_limit(tmp_path):
    db_path = tmp_path / "docs.duckdb"
    with Client(str(db_path), language="en", create=True) as rs:
        for idx in range(10):
            rs.add(f"keep-{idx}", title=f"Keep {idx}", body="common token", metadata={"source": "keep"})
        for idx in range(600):
            rs.add(f"skip-{idx}", title=f"Skip {idx}", body="common token", metadata={"source": "skip"})
        rs.reindex()
        result = rs.search("common", filters={"source": "keep"})
    assert result.total == 10
    assert all(hit.metadata["source"] == "keep" for hit in result.hits)
