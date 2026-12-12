use crate::AnalysisResult;
use std::ops::Range;

use crate::analyzer::{Part, Tokens, grams};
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

// Keep the strongest match at a location. A short gram inside an already
// matched word should not produce an extra highlight or another score.
fn distinct_spans(matches: &mut Vec<Match>, start: usize) {
    let part = &mut matches[start..];
    part.sort_unstable_by(|a, b| {
        a.span
            .start
            .cmp(&b.span.start)
            .then_with(|| tier(b.kind).total_cmp(&tier(a.kind)))
            .then(a.span.end.cmp(&b.span.end))
    });
    let mut kept = 0;
    let mut end = 0;
    for i in 0..part.len() {
        if kept > 0
            && (part[i].span.start == part[kept - 1].span.start
                || (part[i].kind == "partial" && part[i].span.end <= end))
        {
            continue;
        }
        end = end.max(part[i].span.end);
        part.swap(i, kept);
        kept += 1;
    }
    matches.truncate(start + kept);
}

impl Highlights {
    pub fn needs_sequence(&self) -> bool {
        self.fuzzy || !self.phrase.is_empty()
    }

    pub fn evaluate(
        &self,
        analyzer: &Analyzer,
        text: &str,
        require_all: bool,
    ) -> AnalysisResult<Evaluation> {
        let mut tokens = Tokens::default();
        if self.needs_sequence() {
            tokens.sequence = analyzer.sequence(text)?;
        }
        if self.phrase.is_empty() {
            tokens.words = analyzer.indexed_words(text, None)?;
        }
        Ok(self.evaluate_tokens(text, &tokens, &[], require_all))
    }

    pub fn evaluate_tokens(
        &self,
        text: &str,
        tokens: &Tokens,
        other: &[&Tokens],
        require_all: bool,
    ) -> Evaluation {
        let mut score = 0.0;
        let mut matches = Vec::new();
        let seq = &tokens.sequence;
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
            return Evaluation {
                score: best(&matches),
                matches,
            };
        }
        let words = &tokens.words;
        let mut fallback = None;
        for (part, synonym) in &self.parts {
            let start = matches.len();
            let mut complete = true;
            let mut part_score = 0.0;
            for (i, input) in part.words.iter().enumerate() {
                let before = matches.len();
                for word in words {
                    if let Some(kind) = part.match_kind(i, word) {
                        matches.push(Match {
                            span: word.span.clone(),
                            term: input.term.clone(),
                            kind: if *synonym { "synonym" } else { kind },
                        });
                    }
                }
                if self.fuzzy && !synonym && input.fuzzy_allowed() {
                    for (term, span) in seq {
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
                    if other
                        .iter()
                        .flat_map(|field| &field.words)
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
            // Look for secondary occurrences even when a stronger match was
            // found elsewhere. A whole-part alternative replaces an incomplete
            // group, but never adds points to a complete one.
            let primary_end = matches.len();
            if !part.alternatives.is_empty() {
                let keys = fallback.get_or_insert_with(|| {
                    let mut v = Vec::new();
                    crate::variants::alternatives(words, |key, span| v.push((key, span)));
                    for word in words {
                        if let Some(reading) = &word.reading {
                            v.push((format!("r:{reading}"), word.span.clone()));
                        }
                    }
                    v
                });
                for (key, span) in keys.iter() {
                    for input in &part.alternatives {
                        let exact = key == input;
                        if !exact && !(part.editing && key.starts_with(input)) {
                            continue;
                        }
                        let reading = key.starts_with("j:") || key.starts_with("r:");
                        let kind = match (reading, exact) {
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
                        break;
                    }
                }
            }
            if let Some(gram) = &part.gram {
                let mut add = |span| {
                    matches.push(Match {
                        span,
                        term: gram.clone(),
                        kind: "partial",
                    })
                };
                // Search unchanged text directly; keep the original offsets
                // for full-width characters and other length-changing folds.
                if unicode_normalization::is_nfkc_quick(text.chars())
                    == unicode_normalization::IsNormalized::Yes
                    && (!gram.chars().any(char::is_lowercase)
                        || !text.chars().any(char::is_uppercase))
                {
                    for (i, _) in text.char_indices() {
                        if text[i..].starts_with(gram) {
                            add(i..i + gram.len());
                        }
                    }
                } else {
                    grams(text, |s, span| {
                        if s == gram {
                            add(span);
                        }
                    });
                }
            }
            if matches.len() > primary_end {
                let alternative_score = best(&matches[primary_end..]);
                if !complete {
                    matches.drain(start..primary_end);
                    part_score = 0.0;
                }
                part_score = part_score.max(alternative_score);
                complete = true;
            }
            distinct_spans(&mut matches, start);
            if require_all && !complete {
                return Evaluation {
                    score: 0.0,
                    matches: Vec::new(),
                };
            }
            score += part_score;
        }
        matches.sort_unstable_by_key(|m| m.span.start);
        Evaluation { score, matches }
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
