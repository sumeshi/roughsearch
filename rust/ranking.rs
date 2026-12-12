//! Scoring for one whitespace-delimited part of a search. The same plan
//! supplies the match conditions for the snippets and both Python APIs.

use std::ops::Bound::Excluded;

use tantivy::Term;
use tantivy::query::{
    BooleanQuery, BoostQuery, ConstScoreQuery, DisjunctionMaxQuery, FuzzyTermQuery,
    InvertedIndexRangeQuery, PhraseQuery, Query, TermQuery,
};
use tantivy::schema::{Field, IndexRecordOption};

use crate::Fields;
use crate::analyzer::{EDGE_LIMIT, Form, Part, Word};

pub type Clause = Box<dyn Query>;

// Leave room between tiers for title, BM25 and additional matches.
const EXACT: f32 = 16.0;
const PREFIX: f32 = 8.0;
const READING: f32 = 4.0;
const READING_PREFIX: f32 = 2.0;
const PARTIAL: f32 = 1.0;
const TITLE: f32 = 1.2;
const SECONDARY: f32 = 0.15;

fn exact(term: Term, score: f32, bm25_scale: f32) -> Clause {
    let query = TermQuery::new(term, IndexRecordOption::WithFreqs);
    Box::new(BooleanQuery::union(vec![
        Box::new(ConstScoreQuery::new(Box::new(query.clone()), score)),
        Box::new(BoostQuery::new(Box::new(query), score * bm25_scale)),
    ]))
}

fn prefix(mut term: Term, score: f32) -> Clause {
    // The dictionary is byte-sorted. 0xff sorts after every UTF-8 suffix.
    // Exclude the word itself so it doesn't also earn its own prefix bonus.
    let lower = Excluded(term.clone());
    term.append_bytes(&[0xff]);
    let range = InvertedIndexRangeQuery::new(lower, Excluded(term));
    Box::new(ConstScoreQuery::new(Box::new(range), score))
}

impl Fields {
    pub fn term_fields(&self) -> [(Field, f32); 2] {
        [(self.title_terms, TITLE), (self.body_terms, 1.0)]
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
        let Some(gram) = &part.gram else {
            return Box::new(main);
        };

        // A literal substring also occurs in most exact matches. It is a
        // fallback for the entire part, never a second reward for the same text.
        let grams = self.term_fields().into_iter().map(|(field, weight)| {
            let term = Term::from_field_text(field, &format!("g:{gram}"));
            exact(term, PARTIAL * weight, bm25_scale)
        });
        let partial = DisjunctionMaxQuery::with_tie_breaker(grams.collect(), SECONDARY);
        Box::new(DisjunctionMaxQuery::new(vec![
            Box::new(main),
            Box::new(partial),
        ]))
    }

    fn sequence_fields(&self) -> [(Field, f32); 2] {
        [(self.title_sequence, TITLE), (self.body_sequence, 1.0)]
    }

    pub fn phrase(&self, terms: &[String]) -> Clause {
        let mut matches = Vec::new();
        for (field, weight) in self.sequence_fields() {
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
