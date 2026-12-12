mod analyzer;
mod highlight;
mod morphology;
mod query;
mod ranking;
mod storage;
mod suggest;

use std::path::PathBuf;
use std::sync::Mutex;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use tantivy::collector::{Count, TopDocs};
use tantivy::query::{BooleanQuery, Query};
use tantivy::schema::{
    FAST, Field, IndexRecordOption, STORED, STRING, Schema, TextFieldIndexing, TextOptions, Value,
};
use tantivy::{
    DocAddress, IndexReader, IndexWriter, ReloadPolicy, Searcher, TantivyDocument, Term, doc,
};

use highlight::Highlights;
use morphology::Analyzer;
use query::{Request, exact_filter};

fn runtime_error(error: impl std::fmt::Display) -> PyErr {
    PyRuntimeError::new_err(error.to_string())
}

struct Fields {
    id: Field,
    title: Field,
    body: Field,
    title_terms: Field,
    body_terms: Field,
    title_sequence: Field,
    body_sequence: Field,
    metadata: Field,
    suggestions: Field,
}

impl Fields {
    fn schema() -> (Self, Schema) {
        let mut schema = Schema::builder();
        let terms = TextOptions::default().set_indexing_options(
            TextFieldIndexing::default()
                .set_tokenizer("whitespace")
                .set_index_option(IndexRecordOption::WithFreqs),
        );
        let positions = TextOptions::default().set_indexing_options(
            TextFieldIndexing::default()
                .set_tokenizer("whitespace")
                .set_index_option(IndexRecordOption::WithFreqsAndPositions),
        );
        let fields = Self {
            id: schema.add_text_field("id", STRING | FAST),
            title: schema.add_text_field("title", STORED),
            body: schema.add_text_field("body", STORED),
            title_terms: schema.add_text_field("title_terms", terms.clone()),
            body_terms: schema.add_text_field("body_terms", terms),
            title_sequence: schema.add_text_field("title_sequence", positions.clone()),
            body_sequence: schema.add_text_field("body_sequence", positions),
            metadata: schema.add_text_field("metadata", STRING | STORED),
            suggestions: schema.add_text_field("suggestions", STRING),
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

type Row = (String, String, String, Vec<String>);
type Hit = (String, f32, String, String, Vec<String>);
type Reason = (&'static str, &'static str, String, String);

#[pyclass(frozen, module = "roughsearch._native")]
struct NativeIndex {
    fields: Fields,
    analyzer: Analyzer,
    reader: IndexReader,
    writer: Option<Mutex<IndexWriter>>,
}

impl NativeIndex {
    fn write(&self, apply: impl FnOnce(&IndexWriter) -> PyResult<()>) -> PyResult<()> {
        let mut writer = self
            .writer
            .as_ref()
            .ok_or_else(|| PyValueError::new_err("index is read-only"))?
            .lock()
            .map_err(runtime_error)?;
        if let Err(error) = apply(&writer).and_then(|_| {
            let mut commit = writer.prepare_commit().map_err(runtime_error)?;
            commit.set_payload(&self.analyzer.format);
            commit.commit().map_err(runtime_error)
        }) {
            writer.rollback().map_err(runtime_error)?;
            return Err(error);
        }
        self.reader.reload().map_err(runtime_error)
    }

    fn upsert(&self, writer: &IndexWriter, (id, title, body, metadata): Row) -> PyResult<()> {
        let f = &self.fields;
        let id_term = f.id_term(&id)?;
        let mut doc = doc!(f.id => id, f.title => title, f.body => body);
        for value in metadata {
            if value.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
                return Err(PyValueError::new_err("metadata entry is too long"));
            }
            doc.add_text(f.metadata, value);
        }
        for (text, terms, sequence) in [
            (&title, f.title_terms, f.title_sequence),
            (&body, f.body_terms, f.body_sequence),
        ] {
            let indexed = self.analyzer.index_text(text, |key, display| {
                if key.len() + display.len() + 1 < tantivy::tokenizer::MAX_TOKEN_LEN
                    && !key.contains('\0')
                {
                    doc.add_text(f.suggestions, format!("{key}\0{display}"));
                }
            })?;
            doc.add_text(terms, indexed.terms);
            doc.add_text(sequence, indexed.sequence);
        }
        writer.delete_term(id_term);
        writer.add_document(doc).map_err(runtime_error)?;
        Ok(())
    }

    fn hit(
        &self,
        searcher: &Searcher,
        score: f32,
        address: DocAddress,
        highlights: &Highlights,
    ) -> PyResult<Hit> {
        let doc: TantivyDocument = searcher.doc(address).map_err(runtime_error)?;
        let (title, body) = self.fields.stored(&doc)?;
        let snippet = match highlights.snippet(&self.analyzer, body, title)? {
            Some(body) => body,
            None => highlights
                .snippet(&self.analyzer, title, body)?
                .unwrap_or_default(),
        };
        let metadata = doc
            .get_all(self.fields.metadata)
            .filter_map(|v| v.as_str().map(String::from))
            .collect();
        Ok((
            document_id(searcher, address)?,
            score,
            title.to_owned(),
            snippet,
            metadata,
        ))
    }

    fn top_docs(
        &self,
        searcher: &Searcher,
        query: &dyn Query,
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
        if limit == 0 {
            return Ok(Vec::new());
        }
        let collector = TopDocs::with_limit(limit)
            .and_offset(offset)
            .order_by_score();
        searcher.search(query, &collector).map_err(runtime_error)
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
        analyzer: &Analyzer,
        path: Option<PathBuf>,
        read_only: bool,
    ) -> PyResult<Self> {
        let analyzer = analyzer.clone();
        py.detach(move || {
            let (fields, schema) = Fields::schema();
            let (index, writer) = storage::open(path, schema, read_only, &analyzer.format)?;
            let writer = writer.map(Mutex::new);
            let reader = index
                .reader_builder()
                .reload_policy(ReloadPolicy::Manual)
                .try_into()
                .map_err(runtime_error)?;
            Ok(Self {
                fields,
                analyzer,
                reader,
                writer,
            })
        })
    }

    fn reload(&self, py: Python<'_>) -> PyResult<()> {
        py.detach(|| {
            let snapshot = self.reader.searcher();
            if self.writer.is_none() {
                storage::check_format(snapshot.index(), &self.analyzer.format)?;
            }
            self.reader.reload().map_err(runtime_error)
        })
    }

    fn upsert_many(&self, py: Python<'_>, rows: Vec<Row>) -> PyResult<()> {
        if rows.is_empty() {
            return Ok(());
        }
        py.detach(|| {
            self.write(|writer| {
                for row in rows {
                    self.upsert(writer, row)?;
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
        request: &Request,
        limit: isize,
        offset: isize,
    ) -> PyResult<Vec<String>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            self.top_docs(&searcher, &*plan.query, limit, offset)?
                .into_iter()
                .map(|(_, address)| document_id(&searcher, address))
                .collect()
        })
    }

    fn search(
        &self,
        py: Python<'_>,
        request: &Request,
        limit: isize,
        offset: isize,
    ) -> PyResult<Vec<Hit>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            self.top_docs(&searcher, &*plan.query, limit, offset)?
                .into_iter()
                .map(|(score, addr)| self.hit(&searcher, score, addr, &plan.highlights))
                .collect()
        })
    }

    fn count(&self, py: Python<'_>, request: &Request) -> PyResult<usize> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            searcher.search(&*plan.query, &Count).map_err(runtime_error)
        })
    }

    fn explain(
        &self,
        py: Python<'_>,
        request: &Request,
        id: &str,
    ) -> PyResult<Option<(f32, Vec<Reason>)>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            let filtered = BooleanQuery::intersection(vec![
                plan.query,
                exact_filter(self.fields.id_term(id)?),
            ]);
            let matches = self.top_docs(&searcher, &filtered, 1, 0)?;
            let Some(&(score, addr)) = matches.first() else {
                return Ok(None);
            };
            let doc: TantivyDocument = searcher.doc(addr).map_err(runtime_error)?;
            let (title, body) = self.fields.stored(&doc)?;
            let mut reasons = Vec::new();
            for (field, text, other) in [("title", title, body), ("body", body, title)] {
                for m in plan.highlights.matches(&self.analyzer, text, other)? {
                    reasons.push((field, m.kind, m.term, text[m.span].to_owned()));
                }
            }
            Ok(Some((score, reasons)))
        })
    }

    fn suggest(
        &self,
        py: Python<'_>,
        prefix: &str,
        limit: usize,
        filters: Vec<String>,
    ) -> PyResult<Vec<String>> {
        py.detach(|| self.completions(prefix, limit, &filters))
    }
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Analyzer>()?;
    m.add_class::<Request>()?;
    m.add_class::<NativeIndex>()
}
