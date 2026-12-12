mod analyzer;
mod ranking;

use std::path::PathBuf;
use std::sync::Mutex;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use tantivy::collector::TopDocs;
use tantivy::directory::MmapDirectory;
use tantivy::schema::{
    FAST, Field, IndexRecordOption, STORED, STRING, Schema, TextFieldIndexing, TextOptions, Value,
};
use tantivy::{
    DocAddress, Index, IndexReader, IndexWriter, ReloadPolicy, Searcher, TantivyDocument, Term, doc,
};

use analyzer::{Analyzer, Part};

const FORMAT: &str = "roughsearch:2";

fn runtime_error(error: impl std::fmt::Display) -> PyErr {
    PyRuntimeError::new_err(error.to_string())
}

struct Fields {
    id: Field,
    title: Field,
    body: Field,
    title_terms: Field,
    body_terms: Field,
}

impl Fields {
    fn schema() -> (Self, Schema) {
        let mut schema = Schema::builder();
        let terms = TextOptions::default().set_indexing_options(
            TextFieldIndexing::default()
                .set_tokenizer("whitespace")
                .set_index_option(IndexRecordOption::WithFreqs),
        );
        let fields = Self {
            id: schema.add_text_field("id", STRING | FAST),
            title: schema.add_text_field("title", STORED),
            body: schema.add_text_field("body", STORED),
            title_terms: schema.add_text_field("title_terms", terms.clone()),
            body_terms: schema.add_text_field("body_terms", terms),
        };
        (fields, schema.build())
    }

    fn stored<'a>(&self, doc: &'a TantivyDocument) -> PyResult<(&'a str, &'a str)> {
        let text = |field| {
            doc.get_first(field)
                .and_then(|v| v.as_str())
                .ok_or_else(|| runtime_error("missing stored document text"))
        };
        Ok((text(self.title)?, text(self.body)?))
    }

    fn id_term(&self, id: &str) -> PyResult<Term> {
        if id.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
            return Err(PyValueError::new_err("document id is too long"));
        }
        Ok(Term::from_field_text(self.id, id))
    }
}

type Row = (String, String, String);
type Hit = (String, f32, String, String);

#[pyclass(frozen, module = "roughsearch._native")]
struct NativeIndex {
    fields: Fields,
    analyzer: Analyzer,
    reader: IndexReader,
    writer: Mutex<IndexWriter>,
}

impl NativeIndex {
    fn write(&self, apply: impl FnOnce(&IndexWriter) -> PyResult<()>) -> PyResult<()> {
        let mut writer = self.writer.lock().map_err(runtime_error)?;
        if let Err(error) = apply(&writer).and_then(|_| {
            let mut commit = writer.prepare_commit().map_err(runtime_error)?;
            commit.set_payload(FORMAT);
            commit.commit().map_err(runtime_error)
        }) {
            writer.rollback().map_err(runtime_error)?;
            return Err(error);
        }
        self.reader.reload().map_err(runtime_error)
    }

    fn upsert(&self, writer: &IndexWriter, id: &str, title: &str, body: &str) -> PyResult<()> {
        let f = &self.fields;
        let title_terms = self.analyzer.terms(title)?;
        let body_terms = self.analyzer.terms(body)?;
        writer.delete_term(f.id_term(id)?);
        writer
            .add_document(doc!(
                f.id => id, f.title => title, f.body => body,
                f.title_terms => title_terms, f.body_terms => body_terms,
            ))
            .map_err(runtime_error)?;
        Ok(())
    }

    // The prototype stored readings and surface forms in the same term space.
    // Retokenize the live snapshot once, committing the format and data together.
    fn upgrade(&self) -> PyResult<()> {
        let snapshot = self.reader.searcher();
        let meta = snapshot.index().load_metas().map_err(runtime_error)?;
        match meta.payload.as_deref() {
            Some(FORMAT) => return Ok(()),
            Some(_) => return Err(runtime_error("unsupported roughsearch index version")),
            None if snapshot.num_docs() == 0 => return Ok(()),
            None => {}
        }
        self.write(|writer| {
            for (ord, segment) in snapshot.segment_readers().iter().enumerate() {
                for doc_id in segment.doc_ids_alive() {
                    let addr = DocAddress::new(ord as u32, doc_id);
                    let id = document_id(&snapshot, addr)?;
                    let doc: TantivyDocument = snapshot.doc(addr).map_err(runtime_error)?;
                    let (title, body) = self.fields.stored(&doc)?;
                    self.upsert(writer, &id, title, body)?;
                }
            }
            Ok(())
        })
    }

    fn top_docs(
        &self,
        searcher: &Searcher,
        parts: &[Part],
        limit: isize,
        offset: isize,
    ) -> PyResult<Vec<(f32, DocAddress)>> {
        if limit < 0 || offset < 0 {
            return Err(PyValueError::new_err(
                "limit and offset must be non-negative",
            ));
        }
        let (limit, offset) = (limit as usize, offset as usize);
        let available = (searcher.num_docs() as usize).saturating_sub(offset);
        let limit = limit.min(available);
        if parts.is_empty() || limit == 0 {
            return Ok(Vec::new());
        }
        let max_doc = searcher
            .segment_readers()
            .iter()
            .map(|s| u64::from(s.max_doc()))
            .sum();
        let query = self.fields.query(parts, max_doc);
        let collector = TopDocs::with_limit(limit)
            .and_offset(offset)
            .order_by_score();
        searcher.search(&query, &collector).map_err(runtime_error)
    }
}

// The fast field lets search_ids skip document decompression and highlighting.
fn document_id(searcher: &Searcher, address: DocAddress) -> PyResult<String> {
    let fields = searcher.segment_reader(address.segment_ord).fast_fields();
    let ids = fields
        .str("id")
        .map_err(runtime_error)?
        .ok_or_else(|| runtime_error("missing id field"))?;
    let ord = ids
        .ords()
        .first(address.doc_id)
        .ok_or_else(|| runtime_error("missing document id"))?;
    let mut id = String::new();
    if !ids.ord_to_str(ord, &mut id)? {
        return Err(runtime_error("invalid document id"));
    }
    Ok(id)
}

#[pymethods]
impl NativeIndex {
    #[new]
    fn new(
        py: Python<'_>,
        resources: PathBuf,
        dictionary: PathBuf,
        path: Option<PathBuf>,
    ) -> PyResult<Self> {
        py.detach(move || {
            let analyzer = Analyzer::new(resources, dictionary)?;
            let (fields, schema) = Fields::schema();
            let index = match path {
                Some(path) => {
                    std::fs::create_dir_all(&path)?;
                    let dir = MmapDirectory::open(path).map_err(runtime_error)?;
                    Index::open_or_create(dir, schema).map_err(runtime_error)?
                }
                None => Index::create_in_ram(schema),
            };
            let writer = index
                .writer_with_num_threads(1, 32_000_000)
                .map_err(runtime_error)?;
            let reader = index
                .reader_builder()
                .reload_policy(ReloadPolicy::Manual)
                .try_into()
                .map_err(runtime_error)?;
            let native = Self {
                fields,
                analyzer,
                reader,
                writer: Mutex::new(writer),
            };
            native.upgrade()?;
            Ok(native)
        })
    }

    fn upsert_many(&self, py: Python<'_>, rows: Vec<Row>) -> PyResult<()> {
        if rows.is_empty() {
            return Ok(());
        }
        py.detach(|| {
            self.write(|writer| {
                for (id, title, body) in rows {
                    self.upsert(writer, &id, &title, &body)?;
                }
                Ok(())
            })
        })
    }

    fn delete(&self, py: Python<'_>, id: String) -> PyResult<()> {
        py.detach(|| {
            self.write(|writer| {
                writer.delete_term(self.fields.id_term(&id)?);
                Ok(())
            })
        })
    }

    fn search_ids(
        &self,
        py: Python<'_>,
        query: String,
        limit: isize,
        offset: isize,
    ) -> PyResult<Vec<String>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let parts = self.analyzer.query(&query)?;
            self.top_docs(&searcher, &parts, limit, offset)?
                .into_iter()
                .map(|(_, address)| document_id(&searcher, address))
                .collect()
        })
    }

    fn search(
        &self,
        py: Python<'_>,
        query: String,
        limit: isize,
        offset: isize,
    ) -> PyResult<Vec<Hit>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let parts = self.analyzer.query(&query)?;
            let mut hits = Vec::new();
            for (score, address) in self.top_docs(&searcher, &parts, limit, offset)? {
                let doc: TantivyDocument = searcher.doc(address).map_err(runtime_error)?;
                let (title, body) = self.fields.stored(&doc)?;
                let snippet = match self.analyzer.snippet(body, &parts)? {
                    Some(body) => body,
                    None => self.analyzer.snippet(title, &parts)?.unwrap_or_default(),
                };
                hits.push((
                    document_id(&searcher, address)?,
                    score,
                    title.to_owned(),
                    snippet,
                ));
            }
            Ok(hits)
        })
    }
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<NativeIndex>()
}
