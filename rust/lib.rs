mod analyzer;

use std::collections::HashSet;
use std::path::PathBuf;
use std::sync::Mutex;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use tantivy::collector::TopDocs;
use tantivy::directory::MmapDirectory;
use tantivy::query::{BooleanQuery, BoostQuery, Query, TermQuery};
use tantivy::schema::{
    FAST, Field, IndexRecordOption, STORED, STRING, Schema, TextFieldIndexing, TextOptions, Value,
};
use tantivy::{
    DocAddress, Index, IndexReader, IndexWriter, ReloadPolicy, Searcher, TantivyDocument, Term, doc,
};

use analyzer::{Analyzer, Word};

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

    fn id_term(&self, id: &str) -> PyResult<Term> {
        if id.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
            return Err(PyValueError::new_err("document id is too long"));
        }
        Ok(Term::from_field_text(self.id, id))
    }

    // Every query word must match. Its reading and the two fields are alternatives.
    fn clause(&self, word: &Word) -> Box<dyn Query> {
        let mut variants: Vec<Box<dyn Query>> = Vec::new();
        for (i, text) in word.variants().enumerate() {
            for (field, boost) in [(self.title_terms, 3.0), (self.body_terms, 1.0)] {
                let term = Term::from_field_text(field, text);
                let query = TermQuery::new(term, IndexRecordOption::WithFreqs);
                let weight = if i == 0 { boost } else { boost * 0.25 };
                variants.push(Box::new(BoostQuery::new(Box::new(query), weight)));
            }
        }
        Box::new(BooleanQuery::union(variants))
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
        if let Err(error) = apply(&writer).and_then(|_| writer.commit().map_err(runtime_error)) {
            writer.rollback().map_err(runtime_error)?;
            return Err(error);
        }
        self.reader.reload().map_err(runtime_error)
    }

    fn top_docs(
        &self,
        searcher: &Searcher,
        words: &[Word],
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
        if words.is_empty() || limit == 0 {
            return Ok(Vec::new());
        }
        let query =
            BooleanQuery::intersection(words.iter().map(|w| self.fields.clause(w)).collect());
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
            Ok(Self {
                fields,
                analyzer,
                reader,
                writer: Mutex::new(writer),
            })
        })
    }

    fn upsert_many(&self, py: Python<'_>, rows: Vec<Row>) -> PyResult<()> {
        if rows.is_empty() {
            return Ok(());
        }
        py.detach(|| {
            self.write(|writer| {
                let f = &self.fields;
                for (id, title, body) in rows {
                    let title_terms = self.analyzer.terms(&title)?;
                    let body_terms = self.analyzer.terms(&body)?;
                    writer.delete_term(f.id_term(&id)?);
                    writer
                        .add_document(doc!(
                            f.id => id, f.title => title, f.body => body,
                            f.title_terms => title_terms, f.body_terms => body_terms,
                        ))
                        .map_err(runtime_error)?;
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
            let words = self.analyzer.query(&query)?;
            self.top_docs(&searcher, &words, limit, offset)?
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
            let words = self.analyzer.query(&query)?;
            let terms: HashSet<_> = words.iter().flat_map(Word::variants).collect();
            let mut hits = Vec::new();
            for (score, address) in self.top_docs(&searcher, &words, limit, offset)? {
                let doc: TantivyDocument = searcher.doc(address).map_err(runtime_error)?;
                let text = |field| {
                    doc.get_first(field)
                        .and_then(|v| v.as_str())
                        .unwrap_or_default()
                };
                let title = text(self.fields.title);
                let snippet = match self.analyzer.snippet(text(self.fields.body), &terms)? {
                    Some(body) => body,
                    None => self.analyzer.snippet(title, &terms)?.unwrap_or_default(),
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
