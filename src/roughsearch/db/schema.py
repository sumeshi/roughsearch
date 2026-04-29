from __future__ import annotations

SCHEMA_VERSION = 1
FTS_SCHEMA_NAME = "fts_main_documents"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    chunk_id TEXT,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    heading_path TEXT,
    body TEXT NOT NULL,
    language TEXT NOT NULL,
    title_tokens TEXT NOT NULL,
    body_tokens TEXT NOT NULL,
    search_tokens TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    source_uri TEXT,
    content_hash TEXT NOT NULL,
    document_length INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    deleted_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def create_fts_index_sql(overwrite: bool = True) -> str:
    overwrite_value = 1 if overwrite else 0
    return f"""
    PRAGMA create_fts_index(
        'documents',
        'id',
        'search_tokens',
        stemmer='none',
        stopwords='none',
        ignore='(\\s)+',
        strip_accents=0,
        lower=0,
        overwrite={overwrite_value}
    );
    """


def metadata_rows(version: str, analyzer_name: str, default_language: str) -> list[tuple[str, str]]:
    return [
        ("schema_version", str(SCHEMA_VERSION)),
        ("roughsearch_version", version),
        ("analyzer_name", analyzer_name),
        ("default_language", default_language),
    ]
