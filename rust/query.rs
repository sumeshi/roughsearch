//! Compile one request for hit retrieval, ID lookup, counts and explanations.
use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use std::collections::HashMap;
use tantivy::query::{
    BooleanQuery, BoostQuery, ConstScoreQuery, DisjunctionMaxQuery, EmptyQuery, Occur, TermQuery,
    TermSetQuery,
};
use tantivy::schema::IndexRecordOption;
use tantivy::{Searcher, TantivyDocument, Term};

use crate::analyzer::Part;
use crate::highlight::Highlights;
use crate::morphology::normalize;
use crate::ranking::Clause;
use crate::{Fields, Filters, NativeIndex, runtime_error};
use std::ops::Bound::{Excluded, Included};
use tantivy::query::InvertedIndexRangeQuery;

use crate::matcher::Mode;

#[pyclass(name = "NativeQuery", frozen, module = "roughsearch._native")]
pub struct Request {
    pub text: String,
    filter_only: bool,
    pub sort: Option<crate::time::Sort>,
    pub mode: Mode,
    pub fuzzy: bool,
    filters: Filters,
    synonyms: HashMap<String, Vec<String>>,
    source: Option<String>,
}

#[pymethods]
impl Request {
    #[new]
    #[pyo3(signature = (text, mode, fuzzy, filters, synonyms, source, sort=None))]
    fn new(
        text: Option<String>,
        mode: &str,
        fuzzy: bool,
        filters: Filters,
        synonyms: HashMap<String, Vec<String>>,
        source: Option<String>,
        sort: Option<crate::time::Sort>,
    ) -> PyResult<Self> {
        let mode = Mode::parse(mode, fuzzy).map_err(PyValueError::new_err)?;
        if text.is_none() && filters.0.is_empty() && filters.1.is_empty() {
            return Err(PyValueError::new_err(
                "query=None requires at least one filter",
            ));
        }
        Ok(Self {
            sort,
            filter_only: text.is_none(),
            text: text.unwrap_or_default(),
            mode,
            fuzzy,
            filters,
            synonyms,
            source,
        })
    }
}

pub struct Plan {
    pub query: Clause,
    pub highlights: Highlights,
}

pub fn exact_filter(term: Term) -> Clause {
    let q = TermQuery::new(term, IndexRecordOption::Basic);
    Box::new(ConstScoreQuery::new(Box::new(q), 0.0))
}

impl Fields {
    pub fn filters(&self, filters: &Filters) -> Vec<Clause> {
        let mut clauses: Vec<_> = filters
            .0
            .iter()
            .map(|values| -> Clause {
                let term = |value: &String| Term::from_field_text(self.metadata, value);
                match values.as_slice() {
                    [] => Box::new(EmptyQuery),
                    [value] => exact_filter(term(value)),
                    _ => {
                        let set = TermSetQuery::new(values.iter().map(term));
                        Box::new(ConstScoreQuery::new(Box::new(set), 0.0))
                    }
                }
            })
            .collect();
        for (lower, upper) in &filters.1 {
            let query = InvertedIndexRangeQuery::new(
                Included(Term::from_field_text(self.ranges, lower)),
                Excluded(Term::from_field_text(self.ranges, upper)),
            );
            clauses.push(Box::new(ConstScoreQuery::new(Box::new(query), 0.0)));
        }
        clauses
    }
}

struct Planner<'a> {
    index: &'a NativeIndex,
    searcher: &'a Searcher,
    request: &'a Request,
    scale: f32,
    highlights: Highlights,
}

impl Planner<'_> {
    fn group(&mut self, key: &str, mut part: Part, excluded: bool) -> PyResult<Clause> {
        part.prepare(key, self.index.variants);
        let fuzzy = self.request.fuzzy && !excluded;
        let any = !excluded && self.request.mode == Mode::Any;
        let mut words = Vec::new();
        for (i, word) in part.words.iter().enumerate() {
            let mut q = self
                .index
                .fields
                .word_query(word, part.expand(i), self.scale, fuzzy);
            // A mapping for PC should also cover PCの設定 without splitting the user's input.
            if word.term != key {
                q = self.expand(&word.term, q, excluded)?;
            }
            words.push(q);
        }
        let main = self.index.fields.part_query(&part, words, self.scale, any);
        if !excluded {
            self.highlights.parts.push((part, false));
        }
        self.expand(key, main, excluded)
    }

    // Expand only original terms. Even cyclic synonym lists never recurse.
    fn expand(&mut self, key: &str, main: Clause, excluded: bool) -> PyResult<Clause> {
        let Some(alternatives) = self.request.synonyms.get(key) else {
            return Ok(main);
        };
        let mut groups = vec![main];
        for replacement in alternatives {
            let words: Vec<_> = self
                .index
                .analyzer
                .query(replacement, false)?
                .into_iter()
                .flat_map(|part| part.words)
                .collect();
            if words.is_empty() {
                continue;
            }
            let required = words
                .iter()
                .map(|word| self.index.fields.word_query(word, false, self.scale, false))
                .collect();
            // An alternative is one meaning even when it expands to several words.
            let weight = 0.75 / words.len() as f32;
            let q = Box::new(BooleanQuery::intersection(required));
            groups.push(Box::new(BoostQuery::new(q, weight)));
            if !excluded {
                self.highlights.parts.push((
                    Part {
                        alternatives: Vec::new(),
                        words,
                        gram: None,
                        editing: false,
                    },
                    true,
                ));
            }
        }
        Ok(Box::new(DisjunctionMaxQuery::new(groups)))
    }

    fn natural(&mut self, text: &str) -> PyResult<Vec<Clause>> {
        let mut ranked = Vec::new();
        // Limit the dictionary probes and the final number of clauses for long articles.
        for (word, tf) in self
            .index
            .analyzer
            .important(text, self.request.source.is_none())?
            .into_iter()
            .take(256)
        {
            let mut df = 0;
            for (field, _) in self.index.fields.term_fields() {
                let term = Term::from_field_text(field, &format!("w:{}", word.term));
                df += self.searcher.doc_freq(&term).map_err(runtime_error)?;
            }
            let n = self.searcher.num_docs();
            let idf = ((n as f32 + 1.0) / (df.min(n) as f32 + 1.0)).ln();
            let weight = (1.0 + (tf as f32).ln()) * (1.0 + idf);
            ranked.push((weight, word));
        }
        ranked.sort_by(|a, b| b.0.total_cmp(&a.0));
        let mut clauses = Vec::new();
        for (weight, word) in ranked.into_iter().take(32) {
            let key = word.term.clone();
            let part = Part {
                alternatives: Vec::new(),
                words: vec![word],
                gram: None,
                editing: false,
            };
            let group = self.group(&key, part, false)?;
            clauses.push(Box::new(BoostQuery::new(group, weight)) as Clause);
        }
        Ok(clauses)
    }

    fn compile(mut self) -> PyResult<Plan> {
        let req = self.request;
        let filters = self.index.fields.filters(&req.filters);
        if req.filter_only {
            return Ok(Plan {
                query: Box::new(BooleanQuery::intersection(filters)),
                highlights: self.highlights,
            });
        }
        let mut constraints: Vec<_> = filters.into_iter().map(|q| (Occur::Must, q)).collect();
        let mut positives = Vec::new();
        let mut clauses = Vec::new();
        if let Some(id) = &req.source {
            let id_query = exact_filter(self.index.fields.id_term(id)?);
            let docs = self.index.top_docs(self.searcher, &*id_query, 1, 0)?;
            let Some(&(_, addr)) = docs.first() else {
                return Err(PyKeyError::new_err("source document does not exist"));
            };
            let doc: TantivyDocument = self.searcher.doc(addr).map_err(runtime_error)?;
            let (title, body, tags) = self.index.fields.stored(&doc)?;
            clauses = self.natural(&format!("{title} {title} {body} {tags}"))?;
            constraints.push((Occur::MustNot, id_query));
        } else {
            let mut pieces = req.text.split_whitespace().peekable();
            while let Some(piece) = pieces.next() {
                let negative = piece.strip_prefix('-').filter(|s| !s.is_empty());
                if negative.is_none() {
                    positives.push(piece);
                    if matches!(req.mode, Mode::Natural | Mode::Phrase) {
                        continue;
                    }
                }
                let literal = negative.unwrap_or(piece);
                let prefix = req.mode == Mode::Prefix
                    && negative.is_none()
                    && pieces.peek().is_none()
                    && !req.text.ends_with(char::is_whitespace);
                for part in self.index.analyzer.query(literal, prefix)? {
                    let key = normalize(literal);
                    let q = self.group(&key, part, negative.is_some())?;
                    if negative.is_some() {
                        constraints.push((Occur::MustNot, q));
                    } else {
                        clauses.push(q);
                    }
                }
            }
            if req.mode == Mode::Natural {
                clauses = self.natural(&positives.join(" "))?;
            } else if req.mode == Mode::Phrase {
                let seq = self.index.analyzer.sequence(&positives.join(" "))?;
                let tokens: Vec<_> = seq.into_iter().map(|(s, _)| s).collect();
                if !tokens.is_empty() {
                    clauses.push(self.index.fields.phrase(&tokens));
                    self.highlights.phrase = tokens;
                }
            }
        }
        let primary: Clause = if clauses.is_empty() {
            Box::new(EmptyQuery)
        } else if matches!(req.mode, Mode::Any | Mode::Natural) {
            Box::new(BooleanQuery::union(clauses))
        } else {
            Box::new(BooleanQuery::intersection(clauses))
        };
        if req.source.is_none() && req.mode != Mode::Phrase && req.text.len() <= 512 {
            let surfaces = self.index.analyzer.surfaces(&positives.join(" "))?;
            if (2..=16).contains(&surfaces.len()) {
                constraints.push((Occur::Should, self.index.fields.proximity(&surfaces)));
            }
        }
        let query = if constraints.is_empty() {
            primary
        } else {
            constraints.push((Occur::Must, primary));
            Box::new(BooleanQuery::new(constraints))
        };
        Ok(Plan {
            query,
            highlights: self.highlights,
        })
    }
}

impl NativeIndex {
    pub fn plan(&self, searcher: &Searcher, request: &Request) -> PyResult<Plan> {
        let n: u64 = searcher
            .segment_readers()
            .iter()
            .map(|s| u64::from(s.max_doc()))
            .sum();
        // Bound BM25's contribution to 10% within each match tier.
        let scale = 0.1 / (2.2 * (2.0 * n as f32 + 2.0).ln());
        Planner {
            index: self,
            searcher,
            request,
            scale,
            highlights: Highlights {
                fuzzy: request.fuzzy,
                ..Default::default()
            },
        }
        .compile()
    }
}
