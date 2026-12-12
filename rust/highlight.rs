use pyo3::PyResult;
use std::ops::Range;

use crate::analyzer::{Part, grams};
use crate::morphology::Analyzer;

#[derive(Default)]
pub struct Highlights {
    pub parts: Vec<(Part, bool)>,
    pub phrase: Vec<String>,
    pub fuzzy: bool,
}

pub struct Match {
    pub span: Range<usize>,
    pub kind: &'static str,
    pub term: String,
}

// Same one-edit threshold (including adjacent transposition) as FuzzyTermQuery.
fn one_edit(a: &str, b: &str) -> bool {
    let mut a = a.chars();
    let mut b = b.chars();
    loop {
        match (a.next(), b.next()) {
            (None, None) => return false,
            (Some(_), None) => return a.next().is_none(),
            (None, Some(_)) => return b.next().is_none(),
            (Some(x), Some(y)) if x != y => {
                return a.as_str() == b.as_str()
                    || a.as_str().strip_prefix(y) == Some(b.as_str())
                    || b.as_str().strip_prefix(x) == Some(a.as_str())
                    || (a.next() == Some(y) && b.next() == Some(x) && a.as_str() == b.as_str());
            }
            _ => {}
        }
    }
}

impl Highlights {
    pub fn matches(&self, analyzer: &Analyzer, text: &str, other: &str) -> PyResult<Vec<Match>> {
        let mut matches = Vec::new();
        let seq = if self.fuzzy || !self.phrase.is_empty() {
            analyzer.sequence(text)?
        } else {
            Vec::new()
        };
        if !self.phrase.is_empty() {
            for window in seq.windows(self.phrase.len()) {
                if window.iter().map(|(term, _)| term).eq(&self.phrase) {
                    matches.push(Match {
                        span: window[0].1.start..window[window.len() - 1].1.end,
                        kind: "phrase",
                        term: self.phrase.join(" "),
                    });
                }
            }
            return Ok(matches);
        }
        let words = analyzer.indexed_words(text, None)?;
        let mut other_words = None;
        for (part, synonym) in &self.parts {
            let start = matches.len();
            let mut complete = true;
            for (i, input) in part.words.iter().enumerate() {
                let before = matches.len();
                for word in &words {
                    if let Some(kind) = part.match_kind(i, word) {
                        matches.push(Match {
                            span: word.span.clone(),
                            term: input.term.clone(),
                            kind: if *synonym { "synonym" } else { kind },
                        });
                    }
                }
                if before == matches.len() && self.fuzzy && !synonym && input.fuzzy_allowed() {
                    for (term, span) in &seq {
                        if one_edit(&input.term, term) {
                            matches.push(Match {
                                span: span.clone(),
                                term: input.term.clone(),
                                kind: "fuzzy",
                            });
                        }
                    }
                }
                if before == matches.len() && *synonym && part.words.len() > 1 {
                    // An alias like "personal computer" must match in its entirety,
                    // even when title and body supply different words.
                    if other_words.is_none() {
                        other_words = Some(analyzer.indexed_words(other, None)?);
                    }
                    if other_words
                        .iter()
                        .flatten()
                        .any(|w| part.match_kind(i, w).is_some())
                    {
                        continue;
                    }
                    matches.truncate(start);
                    break;
                }
                complete &= matches.len() > before;
            }
            // A gram may span a word boundary (証ト in 認証トークン).
            if !complete && let Some(gram) = &part.gram {
                let mut first = true;
                grams(text, |s, range| {
                    if s == gram {
                        if first {
                            matches.truncate(start);
                            first = false;
                        }
                        matches.push(Match {
                            span: range,
                            term: gram.clone(),
                            kind: "partial",
                        });
                    }
                });
            }
        }
        matches.sort_unstable_by_key(|m| m.span.start);
        Ok(matches)
    }

    pub fn snippet(
        &self,
        analyzer: &Analyzer,
        text: &str,
        other: &str,
    ) -> PyResult<Option<String>> {
        let mut spans = self
            .matches(analyzer, text, other)?
            .into_iter()
            .map(|m| m.span)
            .peekable();
        let Some(first) = spans.peek() else {
            return Ok(None);
        };
        let start = text[..first.start]
            .char_indices()
            .rev()
            .nth(39)
            .map_or(0, |(i, _)| i);
        let end = text[start..]
            .char_indices()
            .nth(180)
            .map_or(text.len(), |(i, _)| start + i)
            .max(first.end);
        let mut html = String::new();
        let mut cursor = start;
        while let Some(mut span) = spans.next_if(|span| span.end <= end) {
            while let Some(next) = spans.next_if(|next| next.start <= span.end && next.end <= end) {
                span.end = span.end.max(next.end);
            }
            html.push_str(&htmlescape::encode_minimal(&text[cursor..span.start]));
            html.push_str("<mark>");
            html.push_str(&htmlescape::encode_minimal(&text[span.start..span.end]));
            html.push_str("</mark>");
            cursor = span.end;
        }
        html.push_str(&htmlescape::encode_minimal(&text[cursor..end]));
        Ok(Some(html))
    }
}
