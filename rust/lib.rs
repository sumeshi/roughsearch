mod analyzer;
mod entities;
mod highlight;
mod maintenance;
mod matcher;
mod morphology;
mod page;
mod query;
mod ranking;
mod scan;
mod storage;
mod suggest;
mod time;
mod variants;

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

use highlight::{Highlights, Reason};
use morphology::Analyzer;
use query::{Request, exact_filter};

type AnalysisResult<T> = PyResult<T>;

fn runtime_error(error: impl std::fmt::Display) -> PyErr {
    PyRuntimeError::new_err(error.to_string())
}

struct Fields {
    id: Field,
    title: Field,
    body: Field,
    weights: (f32, f32, f32),
    tags: Field,
    tags_terms: Field,
    tags_sequence: Field,
    title_surface: Field,
    body_surface: Field,
    tags_surface: Field,
    ranges: Field,
    times: Field,
    title_terms: Field,
    body_terms: Field,
    title_sequence: Field,
    body_sequence: Field,
    metadata: Field,
    suggestions: Field,
    tokens: Field,
}

impl Fields {
    fn schema(weights: (f32, f32, f32)) -> (Self, Schema) {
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
            weights,
            tags: schema.add_text_field("tags", STORED),
            tags_terms: schema.add_text_field("tags_terms", terms.clone()),
            tags_sequence: schema.add_text_field("tags_sequence", positions.clone()),
            title_surface: schema.add_text_field("title_surface", positions.clone()),
            body_surface: schema.add_text_field("body_surface", positions.clone()),
            tags_surface: schema.add_text_field("tags_surface", positions.clone()),
            times: schema.add_json_field("times", FAST),
            ranges: schema.add_text_field("ranges", STRING),
            title_terms: schema.add_text_field("title_terms", terms.clone()),
            body_terms: schema.add_text_field("body_terms", terms),
            title_sequence: schema.add_text_field("title_sequence", positions.clone()),
            body_sequence: schema.add_text_field("body_sequence", positions),
            metadata: schema.add_text_field("metadata", STRING | STORED | FAST),
            suggestions: schema.add_text_field("suggestions", STRING),
            tokens: schema.add_bytes_field("tokens", STORED),
        };
        (fields, schema.build())
    }

    fn stored<'a>(&self, doc: &'a TantivyDocument) -> PyResult<(&'a str, &'a str, &'a str)> {
        let text = |field| {
            doc.get_first(field)
                .and_then(|v| v.as_str())
                .ok_or_else(|| runtime_error("missing stored document text"))
        };
        Ok((text(self.title)?, text(self.body)?, text(self.tags)?))
    }

    fn id_term(&self, id: &str) -> PyResult<Term> {
        if id.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
            return Err(PyValueError::new_err("document id is too long"));
        }
        Ok(Term::from_field_text(self.id, id))
    }
}

type Row = (String, String, String, String, Vec<String>, Vec<String>);
type Hit = (
    String,
    f32,
    String,
    String,
    String,
    Vec<String>,
    Vec<Reason>,
    String,
);
type Filters = (Vec<Vec<String>>, Vec<(String, String)>);

#[pyclass(frozen, module = "roughsearch._native")]
struct NativeIndex {
    fields: Fields,
    variants: bool,
    analyzer: Analyzer,
    reader: IndexReader,
    writer: Option<Mutex<IndexWriter>>,
}

impl NativeIndex {
    fn write(&self, apply: impl FnOnce(&IndexWriter) -> PyResult<bool>) -> PyResult<()> {
        let mut writer = self
            .writer
            .as_ref()
            .ok_or_else(|| PyValueError::new_err("index is read-only"))?
            .lock()
            .map_err(runtime_error)?;
        let result = apply(&writer).and_then(|changed| {
            if !changed {
                return Ok(false);
            }
            let mut commit = writer.prepare_commit().map_err(runtime_error)?;
            commit.set_payload(&self.analyzer.format);
            commit.commit().map_err(runtime_error)?;
            Ok(true)
        });
        if let Err(error) = result {
            writer.rollback().map_err(runtime_error)?;
            return Err(error);
        }
        if result? {
            self.reader.reload().map_err(runtime_error)?;
        }
        Ok(())
    }

    fn prepare(&self, (id, title, body, tags, metadata, ranges): Row) -> PyResult<TantivyDocument> {
        let f = &self.fields;
        let mut doc = doc!(f.id => id, f.title => title, f.body => body, f.tags => tags);
        let mut times = std::collections::BTreeMap::new();
        for range in ranges {
            if range.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
                return Err(PyValueError::new_err("metadata entry is too long"));
            }
            time::record(&mut times, &range);
            doc.add_text(f.ranges, range);
        }
        if !times.is_empty() {
            doc.add_object(f.times, times);
        }
        for value in metadata {
            if value.len() >= tantivy::tokenizer::MAX_TOKEN_LEN {
                return Err(PyValueError::new_err("metadata entry is too long"));
            }
            doc.add_text(f.metadata, value);
        }
        let mut tokens = Vec::with_capacity(3);
        for (text, terms, sequence, surface) in [
            (&title, f.title_terms, f.title_sequence, f.title_surface),
            (&body, f.body_terms, f.body_sequence, f.body_surface),
            (&tags, f.tags_terms, f.tags_sequence, f.tags_surface),
        ] {
            if text.is_empty() {
                tokens.push(Vec::new());
                continue;
            }
            let indexed = self.analyzer.index_text(text, |key, display| {
                if key.len() + display.len() + 1 < tantivy::tokenizer::MAX_TOKEN_LEN
                    && !key.contains('\0')
                {
                    doc.add_text(f.suggestions, format!("{key}\0{display}"));
                }
            })?;
            tokens.push(indexed.tokens);
            doc.add_text(terms, indexed.terms);
            doc.add_text(sequence, indexed.sequence);
            doc.add_text(surface, indexed.surface.join(" "));
        }
        doc.add_bytes(
            f.tokens,
            &serde_json::to_vec(&tokens).map_err(runtime_error)?,
        );
        Ok(doc)
    }

    /// The stored token stream is part of the same commit as the document.
    /// Share its boundaries and readings across snippets, explanations and counts.
    fn visit_matches(
        &self,
        doc: &TantivyDocument,
        highlights: &Highlights,
        mut visit: impl FnMut(&'static str, &str, Vec<highlight::Match>, &[analyzer::Word]),
    ) -> PyResult<()> {
        let bytes = doc
            .get_first(self.fields.tokens)
            .and_then(|v| v.as_bytes())
            .ok_or_else(|| runtime_error("missing stored tokens"))?;
        let [title_tokens, body_tokens, tag_tokens]: [Vec<analyzer::StoredToken>; 3] =
            serde_json::from_slice(bytes).map_err(runtime_error)?;
        let (title, body, tags) = self.fields.stored(doc)?;
        let sequence = highlights.needs_sequence();
        let title_tokens = analyzer::Tokens::restore(title, title_tokens, sequence);
        let body_tokens = analyzer::Tokens::restore(body, body_tokens, sequence);
        // Tags contribute keywords to counts, but their positions are only
        // searchable by fuzzy queries. A phrase cannot bridge separate tags.
        let tag_tokens = analyzer::Tokens::restore(tags, tag_tokens, highlights.fuzzy);
        for (name, text, field, other) in [
            ("body", body, &body_tokens, [&title_tokens, &tag_tokens]),
            ("title", title, &title_tokens, [&body_tokens, &tag_tokens]),
            ("tags", tags, &tag_tokens, [&title_tokens, &body_tokens]),
        ] {
            if text.is_empty() {
                continue;
            }
            let found = highlights.evaluate_tokens(text, field, &other, false);
            visit(
                name,
                text,
                found.matches,
                &field.words[..field.keyword_count],
            );
        }
        Ok(())
    }

    fn batch_hits(
        &self,
        searcher: &Searcher,
        docs: Vec<(f32, DocAddress)>,
        highlights: &Highlights,
    ) -> PyResult<Vec<Hit>> {
        let ids = batch_ids(searcher, &docs)?;
        docs.into_iter()
            .zip(ids)
            .map(|((score, addr), id)| self.hit(searcher, score, addr, highlights, id))
            .collect()
    }

    fn hit(
        &self,
        searcher: &Searcher,
        score: f32,
        address: DocAddress,
        highlights: &Highlights,
        id: String,
    ) -> PyResult<Hit> {
        let doc: TantivyDocument = searcher.doc(address).map_err(runtime_error)?;
        let (title, body, tags) = self.fields.stored(&doc)?;
        let mut snippet = None;
        let mut reasons = Vec::new();
        if !highlights.parts.is_empty() || !highlights.phrase.is_empty() {
            self.visit_matches(&doc, highlights, |name, text, matches, _| {
                if snippet.is_none() {
                    snippet = highlight::snippet(text, &matches);
                }
                reasons.extend(highlight::reasons(name, text, matches));
            })?;
        }
        let metadata = doc
            .get_all(self.fields.metadata)
            .filter_map(|v| v.as_str().map(String::from))
            .collect();
        Ok((
            id,
            score,
            title.to_owned(),
            tags.to_owned(),
            snippet.unwrap_or_default(),
            metadata,
            reasons,
            body.to_owned(),
        ))
    }

    // In automatic mode, prefer literal Japanese text over normalized or
    // phonetic matches. Inspect stored text only, before building snippets.
    fn ranked_docs(
        &self,
        searcher: &Searcher,
        query: &dyn Query,
        sort: Option<&time::Sort>,
        limit: isize,
        offset: isize,
        prefer: Option<(&str, isize)>,
    ) -> PyResult<Vec<(f32, DocAddress)>> {
        if let Some(sort) = sort {
            if limit < 0 || offset < 0 {
                return Err(PyValueError::new_err(
                    "limit and offset must be non-negative",
                ));
            }
            if limit == 0 || offset as u64 >= searcher.num_docs() {
                return Ok(Vec::new());
            }
            let selected = page::collect(
                searcher,
                query,
                Some(sort),
                limit as usize + offset as usize,
                &[],
                None,
                None,
            )?;
            return Ok(selected.docs.into_iter().skip(offset as usize).collect());
        }
        let Some((needle, pool)) = prefer else {
            return self.top_docs(searcher, query, limit, offset);
        };
        if offset != 0 || limit < 0 {
            return Err(PyValueError::new_err(
                "literal ranking expects a nonnegative limit and zero offset",
            ));
        }
        if limit == 0 {
            return Ok(Vec::new());
        }
        let docs = self.top_docs(searcher, query, pool.max(limit), 0)?;
        if docs.len() <= 1 {
            return Ok(docs);
        }
        let size = (limit as usize).min(docs.len());
        let mut literal = Vec::with_capacity(size);
        let mut other = Vec::with_capacity(size);
        for item in docs {
            let doc: TantivyDocument = searcher.doc(item.1).map_err(runtime_error)?;
            let (title, body, _) = self.fields.stored(&doc)?;
            if title.contains(needle) || body.contains(needle) {
                literal.push(item);
                if literal.len() == size {
                    break;
                }
            } else if other.len() < size {
                other.push(item);
            }
        }
        literal.extend(other.into_iter().take(size - literal.len()));
        Ok(literal)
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
    id_at(&id_column(searcher, address.segment_ord)?, address.doc_id)
}

// Decode each dictionary block once per batch, then restore result order.
fn batch_ids(searcher: &Searcher, docs: &[(f32, DocAddress)]) -> PyResult<Vec<String>> {
    if docs.len() <= 1 {
        return docs
            .iter()
            .map(|(_, addr)| document_id(searcher, *addr))
            .collect();
    }
    let mut groups = vec![Vec::new(); searcher.segment_readers().len()];
    for (position, (_, addr)) in docs.iter().enumerate() {
        groups[addr.segment_ord as usize].push((addr.doc_id, position));
    }
    let mut ids = vec![String::new(); docs.len()];
    for (segment, group) in groups
        .into_iter()
        .enumerate()
        .filter(|(_, g)| !g.is_empty())
    {
        let column = id_column(searcher, segment as u32)?;
        let mut sorted = Vec::with_capacity(group.len());
        for (doc, pos) in group {
            let ord = column
                .ords()
                .first(doc)
                .ok_or_else(|| runtime_error("missing document id"))?;
            sorted.push((ord, pos));
        }
        sorted.sort_unstable();
        let ords: Vec<_> = sorted.iter().map(|p| p.0).collect();
        let mut cursor = 0;
        let found = column.dictionary().sorted_ords_to_term_cb(&ords, |bytes| {
            if let Ok(id) = std::str::from_utf8(bytes) {
                ids[sorted[cursor].1] = id.to_owned();
            }
            cursor += 1;
        })?;
        if !found {
            return Err(runtime_error("missing document id"));
        }
    }
    if ids.iter().any(String::is_empty) {
        return Err(runtime_error("invalid document id"));
    }
    Ok(ids)
}

fn id_column(searcher: &Searcher, segment: u32) -> PyResult<tantivy::columnar::StrColumn> {
    searcher
        .segment_reader(segment)
        .fast_fields()
        .str("id")
        .map_err(runtime_error)?
        .ok_or_else(|| runtime_error("missing id field"))
}

fn id_at(ids: &tantivy::columnar::StrColumn, doc_id: u32) -> PyResult<String> {
    let ord = ids
        .ords()
        .first(doc_id)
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
        variants: bool,
        weights: (f32, f32, f32),
    ) -> PyResult<Self> {
        let analyzer = analyzer.clone();
        py.detach(move || {
            let (fields, schema) = Fields::schema(weights);
            let (index, writer) = storage::open(path, schema, read_only, &analyzer.format)?;
            let writer = writer.map(Mutex::new);
            let reader = index
                .reader_builder()
                .reload_policy(ReloadPolicy::Manual)
                .try_into()
                .map_err(runtime_error)?;
            Ok(Self {
                fields,
                variants,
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

    fn stats(&self, py: Python<'_>) -> PyResult<maintenance::Stats> {
        py.detach(|| self.statistics())
    }

    fn sync(
        &self,
        py: Python<'_>,
        rows: Vec<Row>,
        deleted_ids: Vec<String>,
        prune: bool,
    ) -> PyResult<maintenance::Changes> {
        py.detach(|| self.synchronize(rows, deleted_ids, prune))
    }

    fn scan(&self, py: Python<'_>, request: &Request, ids_only: bool) -> PyResult<scan::Scan> {
        py.detach(|| self.start_scan(request, ids_only))
    }

    fn search_page(
        &self,
        py: Python<'_>,
        request: &Request,
        limit: usize,
        facets: Vec<String>,
        group_by: Option<&str>,
        cursor: Option<page::Cursor>,
    ) -> PyResult<page::Page> {
        py.detach(|| self.page(request, limit, &facets, group_by, cursor))
    }

    fn replace_source(&self, py: Python<'_>, source: &str, rows: Vec<Row>) -> PyResult<()> {
        py.detach(|| {
            self.write(|writer| {
                writer.delete_term(Term::from_field_text(self.fields.metadata, source));
                self.replace_batch(writer, rows)?;
                Ok(true)
            })
        })
    }

    fn bodies(&self, py: Python<'_>, ids: Vec<String>) -> PyResult<Vec<String>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            ids.into_iter()
                .map(|id| {
                    let query = exact_filter(self.fields.id_term(&id)?);
                    let matches = self.top_docs(&searcher, &*query, 1, 0)?;
                    let Some((_, addr)) = matches.first() else {
                        return Err(PyValueError::new_err("chunk no longer available"));
                    };
                    let doc: TantivyDocument = searcher.doc(*addr).map_err(runtime_error)?;
                    Ok(self.fields.stored(&doc)?.1.to_owned())
                })
                .collect()
        })
    }

    fn upsert_many(&self, py: Python<'_>, rows: Vec<Row>) -> PyResult<()> {
        if rows.is_empty() {
            return Ok(());
        }
        py.detach(|| {
            self.write(|writer| {
                self.replace_batch(writer, rows)?;
                Ok(true)
            })
        })
    }

    fn delete_many(&self, py: Python<'_>, ids: Vec<String>) -> PyResult<()> {
        py.detach(|| {
            self.write(|writer| {
                let terms = ids
                    .iter()
                    .map(|id| self.fields.id_term(id))
                    .collect::<PyResult<_>>()?;
                self.remove_terms(writer, terms)
            })
        })
    }

    #[pyo3(signature = (request, limit, offset, prefer=None))]
    fn search_ids(
        &self,
        py: Python<'_>,
        request: &Request,
        limit: isize,
        offset: isize,
        prefer: Option<(&str, isize)>,
    ) -> PyResult<Vec<String>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            let docs = self.ranked_docs(
                &searcher,
                &*plan.query,
                request.sort.as_ref(),
                limit,
                offset,
                prefer,
            )?;
            batch_ids(&searcher, &docs)
        })
    }

    #[pyo3(signature = (request, limit, offset, prefer=None))]
    fn search(
        &self,
        py: Python<'_>,
        request: &Request,
        limit: isize,
        offset: isize,
        prefer: Option<(&str, isize)>,
    ) -> PyResult<Vec<Hit>> {
        py.detach(|| {
            let searcher = self.reader.searcher();
            let plan = self.plan(&searcher, request)?;
            let docs = self.ranked_docs(
                &searcher,
                &*plan.query,
                request.sort.as_ref(),
                limit,
                offset,
                prefer,
            )?;
            self.batch_hits(&searcher, docs, &plan.highlights)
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
            let reasons = self
                .hit(&searcher, score, addr, &plan.highlights, id.to_owned())?
                .6;
            Ok(Some((score, reasons)))
        })
    }

    fn cooccurrences(
        &self,
        py: Python<'_>,
        request: &Request,
        limit: usize,
    ) -> PyResult<Vec<(String, usize)>> {
        py.detach(|| self.cooccurring(request, limit))
    }

    fn suggest(
        &self,
        py: Python<'_>,
        prefix: &str,
        limit: usize,
        filters: Filters,
    ) -> PyResult<Vec<String>> {
        py.detach(|| self.completions(prefix, limit, &filters))
    }
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Analyzer>()?;
    m.add_class::<entities::NativeExtractor>()?;
    m.add_class::<Request>()?;
    m.add_class::<matcher::NativeMatcher>()?;
    m.add_class::<NativeIndex>()
}
