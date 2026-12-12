use pyo3::PyResult;
use std::collections::HashMap;
use tantivy::query::{BooleanQuery, EnableScoring, Query};
use tantivy::schema::IndexRecordOption;
use tantivy::{DocSet, TERMINATED, Term};
use wana_kana::{ConvertJapanese, IsJapaneseStr};

use crate::morphology::normalize;
use crate::query::exact_filter;
use crate::{NativeIndex, runtime_error};

impl NativeIndex {
    /// Stream only the prefix range of the suggestion dictionary. Count live
    /// postings so deleted documents cannot leak words, even before a merge.
    pub fn completions(
        &self,
        prefix: &str,
        limit: usize,
        filters: &[String],
    ) -> PyResult<Vec<String>> {
        let prefix = normalize(prefix.trim());
        if prefix.is_empty() || limit == 0 || prefix.contains('\0') {
            return Ok(Vec::new());
        }
        let mut prefixes = vec![prefix.clone()];
        if prefix.as_str().is_hiragana() {
            prefixes.push(prefix.to_katakana());
        }
        let searcher = self.reader.searcher();
        let filter = if filters.is_empty() {
            None
        } else {
            let terms = filters
                .iter()
                .map(|s| exact_filter(Term::from_field_text(self.fields.metadata, s)));
            let q = BooleanQuery::intersection(terms.collect());
            Some(
                q.weight(EnableScoring::disabled_from_searcher(&searcher))
                    .map_err(runtime_error)?,
            )
        };
        let mut counts = HashMap::<String, u64>::new();
        for segment in searcher.segment_readers() {
            let allowed = if let Some(weight) = &filter {
                let mut allowed = vec![false; segment.max_doc() as usize];
                let mut docs = weight.scorer(segment, 1.0).map_err(runtime_error)?;
                while docs.doc() != TERMINATED {
                    allowed[docs.doc() as usize] = true;
                    docs.advance();
                }
                Some(allowed)
            } else {
                None
            };
            let inverted = segment
                .inverted_index(self.fields.suggestions)
                .map_err(runtime_error)?;
            let mut local = HashMap::new();
            for key in &prefixes {
                let mut upper = key.as_bytes().to_owned();
                upper.push(0xff);
                let mut terms = inverted.terms().range().ge(key).lt(upper).into_stream()?;
                while terms.advance() {
                    let encoded = std::str::from_utf8(terms.key()).map_err(runtime_error)?;
                    let Some((_, display)) = encoded.split_once('\0') else {
                        continue;
                    };
                    let n = if allowed.is_none() && !segment.has_deletes() {
                        terms.value().doc_freq
                    } else {
                        let mut postings = inverted
                            .read_postings_from_terminfo(terms.value(), IndexRecordOption::Basic)?;
                        let mut live = 0;
                        while postings.doc() != TERMINATED {
                            let id = postings.doc();
                            if !segment.is_deleted(id)
                                && allowed.as_ref().is_none_or(|a| a[id as usize])
                            {
                                live += 1;
                            }
                            postings.advance();
                        }
                        live
                    };
                    if n > 0 {
                        // Avoid counting the same spelling twice via its reading.
                        let best = local.entry(display.to_owned()).or_insert(0);
                        *best = n.max(*best);
                    }
                }
            }
            for (word, n) in local {
                *counts.entry(word).or_default() += u64::from(n);
            }
        }
        let mut candidates: Vec<_> = counts.into_iter().collect();
        candidates.sort_unstable_by(|(a, na), (b, nb)| nb.cmp(na).then_with(|| a.cmp(b)));
        Ok(candidates.into_iter().take(limit).map(|(s, _)| s).collect())
    }
}
