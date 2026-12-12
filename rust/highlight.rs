use crate::AnalysisResult;
use std::ops::Range;

use crate::analyzer::{Part, grams};
use crate::morphology::Analyzer;

pub struct Evaluation {
    pub matches: Vec<Match>,
    pub score: f32,
}

fn tier(kind: &str) -> f32 {
    match kind {
        "exact" | "phrase" => 16.0,
        "prefix" => 8.0,
        "reading" => 4.0,
        "reading_prefix" => 2.0,
        "variant" => 1.6,
        "partial" => 1.0,
        "variant_prefix" => 0.8,
        _ => 0.5,
    }
}

fn best(matches: &[Match]) -> f32 {
    matches.iter().map(|m| tier(m.kind)).fold(0.0, f32::max)
}

/// Source range in Unicode code points with its local match weight.
/// A document's score can also include proximity or corpus statistics.
pub type Reason = (
    &'static str,
    &'static str,
    String,
    String,
    usize,
    usize,
    f32,
);

pub fn reasons(field: &'static str, text: &str, matches: Vec<Match>) -> Vec<Reason> {
    let mut cursor = 0;
    let mut offset = 0;
    matches
        .into_iter()
        .map(|m| {
            offset += text[cursor..m.span.start].chars().count();
            cursor = m.span.start;
            let matched = &text[m.span];
            (
                field,
                m.kind,
                m.term,
                matched.to_owned(),
                offset,
                offset + matched.chars().count(),
                tier(m.kind),
            )
        })
        .collect()
}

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
    pub fn evaluate(
        &self,
        analyzer: &Analyzer,
        text: &str,
        other: &[&str],
        require_all: bool,
    ) -> AnalysisResult<Evaluation> {
        let mut score = 0.0;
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
            return Ok(Evaluation {
                score: best(&matches),
                matches,
            });
        }
        let words = analyzer.indexed_words(text, None)?;
        let mut other_words = None;
        let mut fallback = None;
        for (part, synonym) in &self.parts {
            let start = matches.len();
            let mut complete = true;
            let mut part_score = 0.0;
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
                        other_words = Some(analyzer.indexed_words(&other.join(" "), None)?);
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
                part_score += best(&matches[before..]);
            }
            if !complete && !part.alternatives.is_empty() {
                let keys = fallback.get_or_insert_with(|| {
                    let mut v = Vec::new();
                    crate::variants::alternatives(&words, |key, span| v.push((key, span)));
                    v
                });
                let mut last = None;
                for (key, span) in keys.iter() {
                    if last == Some(span.start) {
                        continue;
                    }
                    for input in &part.alternatives {
                        let exact = key == input;
                        if !exact && !(part.editing && key.starts_with(input)) {
                            continue;
                        }
                        if last.is_none() {
                            matches.truncate(start);
                        }
                        let kind = match (key.starts_with("j:"), exact) {
                            (true, true) => "reading",
                            (true, false) => "reading_prefix",
                            (false, true) => "variant",
                            (false, false) => "variant_prefix",
                        };
                        matches.push(Match {
                            span: span.clone(),
                            term: input[2..].into(),
                            kind,
                        });
                        last = Some(span.start);
                        break;
                    }
                }
                if last.is_some() {
                    complete = true;
                    part_score = best(&matches[start..]);
                }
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
                if !first {
                    complete = true;
                    part_score = tier("partial");
                }
            }
            if require_all && !complete {
                return Ok(Evaluation {
                    score: 0.0,
                    matches: Vec::new(),
                });
            }
            score += part_score;
        }
        matches.sort_unstable_by_key(|m| m.span.start);
        Ok(Evaluation { score, matches })
    }
}

#[cfg(not(target_arch = "wasm32"))]
pub fn snippet(text: &str, matches: &[Match]) -> Option<String> {
    let first = &matches.first()?.span;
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
    Some(markup(text, matches, start..end))
}

#[cfg(not(target_arch = "wasm32"))]
pub fn markup(text: &str, matches: &[Match], range: Range<usize>) -> String {
    let mut spans = matches.iter().map(|m| m.span.clone()).peekable();
    let Range { start, end } = range;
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
    html
}
