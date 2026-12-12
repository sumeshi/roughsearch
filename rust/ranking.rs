//! Scoring for one whitespace-delimited part of a search. The same plan
//! supplies the match conditions for the snippets and both Python APIs.

use std::ops::Bound::Excluded;

use tantivy::Term;
use tantivy::query::{
    BooleanQuery, BoostQuery, ConstScoreQuery, DisjunctionMaxQuery, InvertedIndexRangeQuery, Query,
    TermQuery,
};
use tantivy::schema::{Field, IndexRecordOption};

use crate::Fields;
use crate::analyzer::{EDGE_LIMIT, Form, Part, Word};

type Clause = Box<dyn Query>;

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
    fn term_fields(&self) -> [(Field, f32); 2] {
        [(self.title_terms, TITLE), (self.body_terms, 1.0)]
    }

    fn word_query(&self, word: &Word, expand: bool, bm25_scale: f32) -> Clause {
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
        Box::new(DisjunctionMaxQuery::with_tie_breaker(matches, SECONDARY))
    }

    fn part_query(&self, part: &Part, bm25_scale: f32) -> Clause {
        let words = part
            .words
            .iter()
            .enumerate()
            .map(|(i, word)| self.word_query(word, part.expand(i), bm25_scale));
        let main = BooleanQuery::intersection(words.collect());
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

    pub fn query(&self, parts: &[Part], max_doc: u64) -> BooleanQuery {
        // Tantivy BM25's TF factor is bounded by 1 + k1 (2.2). Scale by
        // the maximum IDF so rare terms only break ties within a tier.
        let scale = 0.1 / (2.2 * (2.0 * max_doc as f32 + 2.0).ln());
        BooleanQuery::intersection(
            parts
                .iter()
                .map(|part| self.part_query(part, scale))
                .collect(),
        )
    }
}
