//! Collect document counts, facet values and the best hit in each group
//! from a single reader snapshot. Only materialize the requested page.
use crate::time::{Sort, Times};
use crate::{Hit, NativeIndex, query::Request, runtime_error};
use pyo3::{PyResult, exceptions::PyValueError};
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap};
use std::hash::{DefaultHasher, Hash, Hasher};
use tantivy::columnar::{StrColumn, TermOrdHit};
use tantivy::{DocAddress, DocSet, Searcher, TERMINATED, query::EnableScoring};

pub type Cursor = (u64, f32, u32, u32);
pub type Page = (
    usize,
    usize,
    Vec<Hit>,
    HashMap<String, usize>,
    Option<Cursor>,
);

#[derive(Clone, Copy, PartialEq)]
struct Ranked {
    time: u128,
    score: f32,
    address: DocAddress,
}
impl Eq for Ranked {}
impl Ord for Ranked {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .time
            .cmp(&self.time)
            .then_with(|| other.score.total_cmp(&self.score))
            .then(self.address.cmp(&other.address))
    }
}
impl PartialOrd for Ranked {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

// Segment ordinals (tie-breaker) and corpus statistics both belong to the snapshot.
fn snapshot(searcher: &Searcher) -> u64 {
    let mut hash = DefaultHasher::new();
    for segment in searcher.segment_readers() {
        segment.segment_id().hash(&mut hash);
        segment.delete_opstamp().hash(&mut hash);
    }
    hash.finish()
}

// Exact terms start with a JSON field prefix ending in a space. Its
// successor bounds every value of this key in the segment dictionary.
fn ordinals(meta: &StrColumn, prefix: &str) -> PyResult<std::ops::Range<u64>> {
    let bound = |key: &str| -> PyResult<u64> {
        let (TermOrdHit::Exact(ord) | TermOrdHit::Next(ord)) =
            meta.dictionary().term_ord_or_next(key)?;
        Ok(ord)
    };
    let upper = format!("{}!", prefix.trim_end());
    Ok(bound(prefix)?..bound(&upper)?)
}

impl NativeIndex {
    pub fn page(
        &self,
        request: &Request,
        limit: usize,
        facets: &[String],
        group_by: Option<&str>,
        cursor: Option<Cursor>,
    ) -> PyResult<Page> {
        let searcher = self.reader.searcher();
        let plan = self.plan(&searcher, request)?;
        let selected = collect(
            &searcher,
            &*plan.query,
            request.sort.as_ref(),
            limit,
            facets,
            group_by,
            cursor,
        )?;
        let hits = self.batch_hits(&searcher, selected.docs, &plan.highlights)?;
        Ok((
            selected.total,
            selected.distinct,
            hits,
            selected.counts,
            selected.next,
        ))
    }
}

pub struct Selection {
    pub docs: Vec<(f32, DocAddress)>,
    total: usize,
    distinct: usize,
    counts: HashMap<String, usize>,
    next: Option<Cursor>,
}

pub fn collect(
    searcher: &Searcher,
    query: &dyn tantivy::query::Query,
    sort: Option<&Sort>,
    limit: usize,
    facets: &[String],
    group_by: Option<&str>,
    cursor: Option<Cursor>,
) -> PyResult<Selection> {
    let version = snapshot(searcher);
    if limit == 0 {
        return Err(PyValueError::new_err("limit must be positive"));
    }
    let after = if let Some((generation, score, segment, doc)) = cursor {
        if generation != version || !score.is_finite() {
            return Err(PyValueError::new_err("stale or invalid cursor"));
        }
        let reader = searcher
            .segment_readers()
            .get(segment as usize)
            .filter(|s| doc < s.max_doc())
            .ok_or_else(|| PyValueError::new_err("invalid cursor"))?;
        Some(Ranked {
            time: Times::open(reader, sort)?.map_or(0, |t| t.rank(doc)),
            score,
            address: DocAddress::new(segment, doc),
        })
    } else {
        None
    };
    let weight = query
        .weight(EnableScoring::enabled_from_searcher(searcher))
        .map_err(runtime_error)?;
    let mut total = 0;
    let mut groups = HashMap::<String, Ranked>::new();
    let mut counts = HashMap::new();
    let mut heap = BinaryHeap::new();
    let mut distinct = 0;
    let mut collect = |rank: Ranked| {
        distinct += 1;
        if after.is_none_or(|last| rank > last) {
            if heap.len() <= limit {
                heap.push(rank);
            } else if let Some(mut worst) = heap.peek_mut()
                && rank < *worst
            {
                *worst = rank;
            }
        }
    };
    for (ord, segment) in searcher.segment_readers().iter().enumerate() {
        let mut scorer = weight.scorer(segment, 1.0).map_err(runtime_error)?;
        let times = Times::open(segment, sort)?;
        let meta = if group_by.is_some() || !facets.is_empty() {
            segment
                .fast_fields()
                .str("metadata")
                .map_err(runtime_error)?
        } else {
            None
        };
        let mut group_range = 0..0;
        let mut facet_ranges = Vec::new();
        if let Some(meta) = &meta {
            if let Some(prefix) = group_by {
                group_range = ordinals(meta, prefix)?;
            }
            for prefix in facets {
                facet_ranges.push(ordinals(meta, prefix)?);
            }
        }
        // Accumulate by segment-local ordinal. Decode each selected
        // value only once when merging across segments.
        let mut buckets = HashMap::<u64, (usize, Option<Ranked>)>::new();
        while scorer.doc() != TERMINATED {
            let doc = scorer.doc();
            if !segment.is_deleted(doc) {
                total += 1;
                let rank = Ranked {
                    time: times.as_ref().map_or(0, |t| t.rank(doc)),
                    score: scorer.score(),
                    address: DocAddress::new(ord as u32, doc),
                };
                let mut grouped = false;
                if let Some(meta) = &meta {
                    for key in meta.term_ords(doc) {
                        let is_group = group_range.contains(&key);
                        let is_facet = facet_ranges.iter().any(|r| r.contains(&key));
                        if !is_group && !is_facet {
                            continue;
                        }
                        let (count, best) = buckets.entry(key).or_default();
                        if is_facet {
                            *count += 1;
                        }
                        if is_group {
                            grouped = true;
                            *best = Some(rank.min(best.unwrap_or(rank)));
                        }
                    }
                }
                if !grouped {
                    collect(rank);
                }
            }
            scorer.advance();
        }
        if let Some(meta) = meta {
            for (key, (count, best)) in buckets {
                let mut value = String::new();
                meta.ord_to_str(key, &mut value)?;
                if count > 0 {
                    *counts.entry(value.clone()).or_default() += count;
                }
                if let Some(rank) = best {
                    let current = groups.entry(value).or_insert(rank);
                    *current = rank.min(*current);
                }
            }
        }
    }
    // Choose the representative before applying the cursor, so groups
    // cannot reappear with a lower-ranked document on the next page.
    for best in groups.into_values() {
        collect(best);
    }
    let more = heap.len() > limit;
    if more {
        heap.pop();
    }
    let next = heap
        .peek()
        .filter(|_| more)
        .map(|r| (version, r.score, r.address.segment_ord, r.address.doc_id));
    let docs = heap
        .into_sorted_vec()
        .into_iter()
        .map(|r| (r.score, r.address))
        .collect();
    Ok(Selection {
        docs,
        total,
        distinct,
        counts,
        next,
    })
}
