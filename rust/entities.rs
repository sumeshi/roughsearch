//! Match a whole lexicon in one pass per spelling, with offsets in the original text.
use crate::highlight::{Match, Reason, reasons};
use crate::morphology::{Analyzer, normalize};
use crate::runtime_error;
use aho_corasick::AhoCorasick;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::collections::HashMap;
use std::ops::Range;
use sudachi::analysis::Mode;

fn fold(text: &str, variants: bool) -> String {
    if !variants {
        return text.to_owned();
    }
    // Do not lemmatize for replacement: 食べる should not rewrite 食べ in 食べた.
    normalize(text)
        .chars()
        .map(|c| match c {
            'ぁ'..='ゖ' => char::from_u32(c as u32 + 0x60).unwrap(),
            _ => c,
        })
        .collect()
}

struct Patterns {
    matcher: AhoCorasick,
    labels: Vec<String>,
}

impl Patterns {
    fn build(entries: HashMap<String, Option<String>>) -> PyResult<Self> {
        let (keys, labels): (Vec<_>, Vec<_>) = entries
            .into_iter()
            .filter_map(|(key, label)| label.map(|value| (key, value)))
            .unzip();
        let matcher = AhoCorasick::new(keys).map_err(runtime_error)?;
        Ok(Self { matcher, labels })
    }

    fn find(&self, line: &Line, kind: &'static str, best: &mut [Option<Match>]) {
        // Reject hits inside a token before choosing the longest valid match.
        // This keeps "Py" out of "Python", including when another alias overlaps.
        for hit in self.matcher.find_overlapping_iter(&line.text) {
            let Ok(first) = line.starts.binary_search_by_key(&hit.start(), |p| p.0) else {
                continue;
            };
            let Ok(last) = line.ends.binary_search_by_key(&hit.end(), |p| p.0) else {
                continue;
            };
            let span = line.starts[first].1..line.ends[last].1;
            if best[first].as_ref().is_none_or(|m| m.span.end < span.end) {
                best[first] = Some(Match {
                    span,
                    term: self.labels[hit.pattern()].clone(),
                    kind,
                });
            }
        }
    }
}

// Normalization and readings can change the length of every token.
#[derive(Default)]
struct Line {
    text: String,
    starts: Vec<(usize, usize)>,
    ends: Vec<(usize, usize)>,
}

impl Line {
    fn push(&mut self, gap: &str, span: &Range<usize>, token: &str, variants: bool) {
        if !gap.is_empty() {
            self.text.push_str(&fold(gap, variants));
        }
        self.starts.push((self.text.len(), span.start));
        self.text.push_str(&fold(token, variants));
        self.ends.push((self.text.len(), span.end));
    }
}

#[pyclass(frozen, module = "roughsearch._native")]
pub struct NativeExtractor {
    analyzer: Analyzer,
    variants: bool,
    spellings: Patterns,
    readings: Option<Patterns>,
}

#[pymethods]
impl NativeExtractor {
    #[new]
    fn new(
        py: Python<'_>,
        analyzer: &Analyzer,
        entries: Vec<(String, String)>,
        variants: bool,
        readings: bool,
    ) -> PyResult<Self> {
        py.detach(|| {
            let mut spellings = HashMap::new();
            let mut sounds = HashMap::new();
            for (alias, label) in entries {
                let key = fold(&alias, variants);
                if let Some(Some(other)) = spellings.insert(key, Some(label.clone()))
                    && other != label
                {
                    return Err(PyValueError::new_err(format!("ambiguous alias: {alias}")));
                }
                if readings {
                    let mut sound = Line::default();
                    let mut last = 0;
                    analyzer.visit(&alias, Mode::A, |t| {
                        let gap = &alias[last..t.span.start];
                        last = t.span.end;
                        let part = if t.reading.is_empty() {
                            &alias[t.span.clone()]
                        } else {
                            t.reading
                        };
                        sound.push(gap, &t.span, part, true);
                    })?;
                    // Ambiguous readings cannot identify a single entity.
                    let prior = sounds
                        .entry(sound.text)
                        .or_insert_with(|| Some(label.clone()));
                    if prior.as_ref() != Some(&label) {
                        *prior = None;
                    }
                }
            }
            Ok(Self {
                analyzer: analyzer.clone(),
                variants,
                spellings: Patterns::build(spellings)?,
                readings: readings.then(|| Patterns::build(sounds)).transpose()?,
            })
        })
    }

    fn matches(&self, py: Python<'_>, text: &str) -> PyResult<Vec<Reason>> {
        py.detach(|| {
            let mut surface = Line::default();
            let mut reading = Line::default();
            let mut last = 0;
            self.analyzer.visit(text, Mode::A, |t| {
                let gap = &text[last..t.span.start];
                let raw = &text[t.span.clone()];
                last = t.span.end;
                surface.push(gap, &t.span, raw, self.variants);
                if self.readings.is_some() {
                    let part = if t.reading.is_empty() { raw } else { t.reading };
                    reading.push(gap, &t.span, part, true);
                }
            })?;
            let mut best: Vec<_> = (0..surface.starts.len()).map(|_| None).collect();
            self.spellings.find(&surface, "exact", &mut best);
            if let Some(patterns) = &self.readings {
                patterns.find(&reading, "reading", &mut best);
            }
            let mut end = 0;
            let mut selected = Vec::new();
            for m in best.into_iter().flatten() {
                if m.span.start >= end {
                    end = m.span.end;
                    selected.push(m);
                }
            }
            Ok(reasons("text", text, selected))
        })
    }
}
