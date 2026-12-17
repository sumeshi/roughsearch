//! Scoring for one whitespace-delimited part of a search. The same plan
//! supplies the match conditions for the snippets and both Python APIs.

use std::ops::Bound::Excluded;

use tantivy::query::{
    BooleanQuery, BoostQuery, ConstScoreQuery, DisjunctionMaxQuery, EnableScoring, Explanation,
    FuzzyTermQuery, InvertedIndexRangeQuery, PhraseQuery, Query, Scorer, TermQuery, Weight,
};
use tantivy::schema::{Field, IndexRecordOption};
use tantivy::{DocId, DocSet, SegmentReader, Term};

use crate::Fields;
use crate::analyzer::{EDGE_LIMIT, Form, Part, Word};

pub type Clause = Box<dyn Query>;

// Leave room between tiers for title, BM25 and additional matches.
const EXACT: f32 = 16.0;
const PREFIX: f32 = 8.0;
const READING: f32 = 4.0;
const READING_PREFIX: f32 = 2.0;
const PARTIAL: f32 = 1.0;
const SECONDARY: f32 = 0.15;

// Apply the fixed tier and BM25 to the same posting cursor. Two clauses
// for the same term would decode and merge every matching document twice.
#[derive(Clone, Debug)]
struct Tier<T> {
    inner: T,
    base: f32,
}

impl<Q: Query + Clone + 'static> Query for Tier<Q> {
    fn weight(&self, scoring: EnableScoring<'_>) -> tantivy::Result<Box<dyn Weight>> {
        let inner = self.inner.weight(scoring)?;
        if !scoring.is_scoring_enabled() {
            return Ok(inner);
        }
        Ok(Box::new(Tier {
            inner,
            base: self.base,
        }))
    }
    fn query_terms<'a>(&'a self, visit: &mut dyn FnMut(&'a Term, bool)) {
        self.inner.query_terms(visit);
    }
}

impl Weight for Tier<Box<dyn Weight>> {
    fn scorer(&self, reader: &SegmentReader, boost: f32) -> tantivy::Result<Box<dyn Scorer>> {
        // Preserve the empty scorer so disjunctions can skip absent fields.
        let inner = self.inner.scorer(reader, boost)?;
        if inner.doc() == tantivy::TERMINATED {
            return Ok(Box::new(tantivy::query::EmptyScorer));
        }
        Ok(Box::new(Tier {
            inner,
            base: self.base * boost,
        }))
    }
    fn explain(&self, reader: &SegmentReader, doc: DocId) -> tantivy::Result<Explanation> {
        let bm25 = self.inner.explain(reader, doc)?;
        let mut result = Explanation::new("match tier + BM25", self.base + bm25.value());
        result.add_const("match tier", self.base);
        result.add_detail(bm25);
        Ok(result)
    }
}

impl DocSet for Tier<Box<dyn Scorer>> {
    fn advance(&mut self) -> DocId {
        self.inner.advance()
    }
    fn seek(&mut self, target: DocId) -> DocId {
        self.inner.seek(target)
    }
    fn doc(&self) -> DocId {
        self.inner.doc()
    }
    fn size_hint(&self) -> u32 {
        self.inner.size_hint()
    }
}

impl Scorer for Tier<Box<dyn Scorer>> {
    fn score(&mut self) -> f32 {
        self.base + self.inner.score()
    }
}

fn exact(term: Term, score: f32, bm25_scale: f32) -> Clause {
    let query = TermQuery::new(term, IndexRecordOption::WithFreqs);
    Box::new(Tier {
        inner: BoostQuery::new(Box::new(query), score * bm25_scale),
        base: score,
    })
}

fn prefix(mut term: Term, score: f32) -> Clause {
    // The dictionary is byte-sorted. 0xff sorts after every UTF-8 suffix.
    // Exclude the word itself so it doesn't also earn its own prefix bonus.
    let lower = Excluded(term.clone());
    term.append_bytes(&[0xff]);
    let range = InvertedIndexRangeQuery::new(lower, Excluded(term));
    Box::new(Tier {
        inner: ConstScoreQuery::new(Box::new(range), 0.0),
        base: score,
    })
}

impl Fields {
    pub fn term_fields(&self) -> [(Field, f32); 3] {
        [
            (self.title_terms, self.weights.0),
            (self.body_terms, self.weights.1),
            (self.tags_terms, self.weights.2),
        ]
    }

    pub fn word_query(&self, word: &Word, expand: bool, bm25_scale: f32, fuzzy: bool) -> Clause {
        let mut matches = Vec::new();
        for (field, weight) in self.term_fields() {
            for (form, text) in word.keys() {
                let (full, start) = match form {
                    Form::Reading => (READING, READING_PREFIX),
                    Form::Word => (EXACT, PREFIX),
                };
                let key = format!("{}{text}", form.tag());
                let term = Term::from_field_text(field, &key);
                matches.push(exact(term.clone(), full * weight, bm25_scale));
                if expand {
                    let clause = if text.chars().count() <= EDGE_LIMIT {
                        let edge = Term::from_field_text(field, &format!("^{key}"));
                        exact(edge, start * weight, bm25_scale)
                    } else {
                        prefix(term, start * weight)
                    };
                    matches.push(clause);
                }
            }
        }
        let main: Clause = Box::new(DisjunctionMaxQuery::with_tie_breaker(matches, SECONDARY));
        if !fuzzy || !word.fuzzy_allowed() {
            return main;
        }
        // Use the untagged sequence fields so edits cannot cross term namespaces.
        let mut alternatives = vec![main];
        for (field, weight) in self.sequence_fields() {
            let term = Term::from_field_text(field, &word.term);
            let typo = FuzzyTermQuery::new(term, 1, true);
            alternatives.push(Box::new(ConstScoreQuery::new(Box::new(typo), 0.5 * weight)));
        }
        Box::new(DisjunctionMaxQuery::new(alternatives))
    }

    pub fn part_query(
        &self,
        part: &Part,
        words: Vec<Clause>,
        bm25_scale: f32,
        any: bool,
    ) -> Clause {
        let main = if any {
            BooleanQuery::union(words)
        } else {
            BooleanQuery::intersection(words)
        };
        let mut alternatives: Vec<Clause> = vec![Box::new(main)];
        for key in &part.alternatives {
            let tier = if key.starts_with("j:") || key.starts_with("r:") {
                READING
            } else {
                1.6
            };
            for (field, weight) in self.term_fields() {
                let term = Term::from_field_text(field, key);
                alternatives.push(exact(term.clone(), tier * weight, bm25_scale));
                if part.editing {
                    alternatives.push(prefix(term, tier * 0.5 * weight));
                }
            }
        }
        if let Some(gram) = &part.gram {
            // A literal substring also occurs in most exact matches. It is a
            // fallback for the entire part, never a second reward for the same text.
            let grams = self.term_fields().into_iter().map(|(field, weight)| {
                let term = Term::from_field_text(field, &format!("g:{gram}"));
                exact(term, PARTIAL * weight, bm25_scale)
            });
            let partial = DisjunctionMaxQuery::with_tie_breaker(grams.collect(), SECONDARY);
            alternatives.push(Box::new(partial));
        }
        if alternatives.len() == 1 {
            alternatives.pop().unwrap()
        } else {
            Box::new(DisjunctionMaxQuery::new(alternatives))
        }
    }

    fn sequence_fields(&self) -> [(Field, f32); 3] {
        [
            (self.title_sequence, self.weights.0),
            (self.body_sequence, self.weights.1),
            (self.tags_sequence, self.weights.2),
        ]
    }

    // Surface forms preserve auxiliaries and inflections omitted from the
    // keyword query. Only boost existing matches, never change eligibility.
    pub fn proximity(&self, surfaces: &[String]) -> Clause {
        let mut clauses = Vec::new();
        for key in crate::analyzer::cues(surfaces) {
            for (field, weight) in self.term_fields() {
                let query =
                    TermQuery::new(Term::from_field_text(field, &key), IndexRecordOption::Basic);
                clauses
                    .push(Box::new(ConstScoreQuery::new(Box::new(query), 4.0 * weight)) as Clause);
            }
        }
        for (field, weight) in [
            (self.title_surface, self.weights.0),
            (self.body_surface, self.weights.1),
            (self.tags_surface, self.weights.2),
        ] {
            let terms: Vec<_> = surfaces
                .iter()
                .map(|s| Term::from_field_text(field, s))
                .collect();
            for (slop, bonus) in [(0, 8.0), (1, 3.0), (5, 1.0)] {
                let mut phrase = PhraseQuery::new(terms.clone());
                phrase.set_slop(slop);
                clauses.push(
                    Box::new(ConstScoreQuery::new(Box::new(phrase), bonus * weight)) as Clause,
                );
            }
        }
        Box::new(DisjunctionMaxQuery::new(clauses))
    }

    pub fn phrase(&self, terms: &[String]) -> Clause {
        let mut matches = Vec::new();
        // A phrase must be inside a single title or body, never across tags.
        for (field, weight) in [
            (self.title_sequence, self.weights.0),
            (self.body_sequence, self.weights.1),
        ] {
            let tokens: Vec<_> = terms
                .iter()
                .map(|s| Term::from_field_text(field, s))
                .collect();
            let phrase: Clause = if tokens.len() == 1 {
                Box::new(TermQuery::new(
                    tokens[0].clone(),
                    IndexRecordOption::WithFreqs,
                ))
            } else {
                Box::new(PhraseQuery::new(tokens))
            };
            matches.push(Box::new(BoostQuery::new(phrase, weight)) as Clause);
        }
        Box::new(DisjunctionMaxQuery::with_tie_breaker(matches, SECONDARY))
    }
}
