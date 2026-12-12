//! Evaluate a pre-tokenized query against individual strings, without a writer.
use crate::Reason;
use crate::analyzer::{Part, cues};
use crate::highlight::{Evaluation, Highlights, markup, reasons};
use crate::morphology::{Analyzer, normalize};
use crate::query::{Mode, Request};
use pyo3::prelude::*;

#[pyclass(frozen, module = "roughsearch._native")]
pub struct NativeMatcher {
    analyzer: Analyzer,
    positive: Highlights,
    negative: Vec<Highlights>,
    require_all: bool,
    surfaces: Vec<String>,
    cues: Vec<String>,
}

impl NativeMatcher {
    fn evaluate(&self, text: &str) -> PyResult<Evaluation> {
        let mut result = self
            .positive
            .evaluate(&self.analyzer, text, &[], self.require_all)?;
        if result.score > 0.0 {
            for excluded in &self.negative {
                if excluded.evaluate(&self.analyzer, text, &[], true)?.score > 0.0 {
                    return Ok(Evaluation {
                        score: 0.0,
                        matches: vec![],
                    });
                }
            }
            if !self.surfaces.is_empty() {
                let tokens = self.analyzer.surfaces(text)?;
                let mut bonus = proximity(&self.surfaces, &tokens);
                if !self.cues.is_empty() && cues(&tokens).iter().any(|key| self.cues.contains(key))
                {
                    bonus = bonus.max(4.0);
                }
                result.score += bonus;
            }
        }
        Ok(result)
    }
}

fn proximity(terms: &[String], tokens: &[String]) -> f32 {
    let mut best = 0.0_f32;
    for (i, word) in tokens.iter().enumerate() {
        if word != &terms[0] {
            continue;
        }
        let mut matched = 1;
        for (j, next) in tokens[i + 1..].iter().take(terms.len() + 4).enumerate() {
            if next == &terms[matched] {
                matched += 1;
                if matched == terms.len() {
                    let gap = j + 2 - matched;
                    best = best.max(match gap {
                        0 => 8.0,
                        1 => 3.0,
                        _ => 1.0,
                    });
                    break;
                }
            }
        }
    }
    best
}

#[pymethods]
impl NativeMatcher {
    #[new]
    fn new(analyzer: &Analyzer, request: &Request, variants: bool) -> PyResult<Self> {
        let mut positive = Highlights {
            fuzzy: request.fuzzy,
            ..Default::default()
        };
        let mut negative = Vec::new();
        let mut pieces = request.text.split_whitespace().peekable();
        let mut literals = Vec::new();
        while let Some(piece) = pieces.next() {
            let exclude = piece.strip_prefix('-').filter(|s| !s.is_empty());
            if exclude.is_none() {
                literals.push(piece);
                if matches!(request.mode, Mode::Phrase | Mode::Natural) {
                    continue;
                }
            }
            let literal = exclude.unwrap_or(piece);
            let editing = request.mode == Mode::Prefix
                && exclude.is_none()
                && pieces.peek().is_none()
                && !request.text.ends_with(char::is_whitespace);
            for mut part in analyzer.query(literal, editing)? {
                part.prepare(&normalize(literal), variants);
                if exclude.is_some() {
                    negative.push(Highlights {
                        parts: vec![(part, false)],
                        ..Default::default()
                    });
                } else {
                    positive.parts.push((part, false));
                }
            }
        }
        let text = literals.join(" ");
        if request.mode == Mode::Phrase {
            positive.phrase = analyzer
                .sequence(&text)?
                .into_iter()
                .map(|(s, _)| s)
                .collect();
        } else if request.mode == Mode::Natural {
            for (word, _) in analyzer.important(&text, true)?.into_iter().take(32) {
                let key = word.term.clone();
                let mut part = Part {
                    words: vec![word],
                    alternatives: Vec::new(),
                    editing: false,
                    gram: None,
                };
                part.prepare(&key, variants);
                positive.parts.push((part, false));
            }
        }
        let mut surfaces = Vec::new();
        if request.mode != Mode::Phrase && text.len() <= 512 {
            surfaces = analyzer.surfaces(&text)?;
            if !(2..=16).contains(&surfaces.len()) {
                surfaces.clear();
            }
        }
        Ok(Self {
            analyzer: analyzer.clone(),
            positive,
            negative,
            require_all: !matches!(request.mode, Mode::Any | Mode::Natural),
            cues: cues(&surfaces),
            surfaces,
        })
    }

    fn score(&self, py: Python<'_>, text: &str) -> PyResult<f32> {
        py.detach(|| Ok(self.evaluate(text)?.score))
    }

    fn matches(&self, py: Python<'_>, text: &str) -> PyResult<Vec<Reason>> {
        py.detach(|| Ok(reasons("text", text, self.evaluate(text)?.matches)))
    }

    fn highlight(&self, py: Python<'_>, text: &str) -> PyResult<String> {
        py.detach(|| Ok(markup(text, &self.evaluate(text)?.matches, 0..text.len())))
    }
}
