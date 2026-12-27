//! A forward-only, snapshot-pinned walk. Never rerun a query for the next batch.
use crate::{Hit, NativeIndex, batch_ids, highlight::Highlights, query::Request, runtime_error};
use pyo3::prelude::*;
use std::sync::Mutex;
use tantivy::{
    DocAddress, Searcher, TERMINATED,
    query::{EnableScoring, Scorer, Weight},
};

#[pyclass(frozen, module = "roughsearch._native")]
pub struct Scan {
    searcher: Searcher,
    weight: Box<dyn Weight>,
    highlights: Highlights,
    state: Mutex<State>,
}

#[derive(Default)]
struct State {
    segment: u32,
    scorer: Option<Box<dyn Scorer>>,
}

impl NativeIndex {
    pub fn start_scan(&self, request: &Request, ids_only: bool) -> PyResult<Scan> {
        let searcher = self.reader.searcher();
        let plan = self.plan(&searcher, request)?;
        let scoring = if ids_only {
            EnableScoring::disabled_from_searcher(&searcher)
        } else {
            EnableScoring::enabled_from_searcher(&searcher)
        };
        let weight = plan.query.weight(scoring).map_err(runtime_error)?;
        Ok(Scan {
            searcher,
            weight,
            highlights: plan.highlights,
            state: Mutex::default(),
        })
    }
}

impl Scan {
    fn batch(&self, size: usize, scored: bool) -> PyResult<Vec<(f32, DocAddress)>> {
        let mut state = self.state.lock().map_err(runtime_error)?;
        let State { segment, scorer } = &mut *state;
        let mut out = Vec::new();
        while let Some(reader) = self.searcher.segment_readers().get(*segment as usize) {
            let current = match scorer {
                Some(s) => s,
                None => scorer.insert(self.weight.scorer(reader, 1.0).map_err(runtime_error)?),
            };
            while current.doc() != TERMINATED {
                let doc = current.doc();
                if !reader.is_deleted(doc) {
                    let score = if scored { current.score() } else { 0.0 };
                    out.push((score, DocAddress::new(*segment, doc)));
                }
                current.advance();
                if out.len() >= size {
                    return Ok(out);
                }
            }
            *segment += 1;
            *scorer = None;
        }
        Ok(out)
    }
}

#[pymethods]
impl Scan {
    fn ids(&self, py: Python<'_>, size: usize) -> PyResult<Vec<String>> {
        py.detach(|| batch_ids(&self.searcher, &self.batch(size, false)?))
    }

    fn hits(&self, py: Python<'_>, index: &NativeIndex, size: usize) -> PyResult<Vec<Hit>> {
        py.detach(|| index.batch_hits(&self.searcher, self.batch(size, true)?, &self.highlights))
    }
}
