use pyo3::PyResult;
use std::collections::{HashMap, HashSet};
use tantivy::query::{BooleanQuery, EnableScoring, Query};
use tantivy::schema::IndexRecordOption;
use tantivy::{DocAddress, DocSet, TERMINATED, TantivyDocument};
use wana_kana::{ConvertJapanese, IsJapaneseStr};

use crate::morphology::normalize;
use crate::{Filters, NativeIndex, Request, analyzer, runtime_error, variants};

impl NativeIndex {
    /// Count each non-query keyword once per matching document, across all fields.
    pub fn cooccurring(&self, request: &Request, limit: usize) -> PyResult<Vec<(String, usize)>> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let searcher = self.reader.searcher();
        let plan = self.plan(&searcher, request)?;
        let weight = plan
            .query
            .weight(EnableScoring::disabled_from_searcher(&searcher))
            .map_err(runtime_error)?;
        let mut counts = HashMap::<String, usize>::new();
        let mut seen = HashSet::new();
        for (ord, segment) in searcher.segment_readers().iter().enumerate() {
            let mut scorer = weight.scorer(segment, 1.0).map_err(runtime_error)?;
            while scorer.doc() != TERMINATED {
                let doc = scorer.doc();
                scorer.advance();
                if segment.is_deleted(doc) {
                    continue;
                }
                let stored: TantivyDocument = searcher
                    .doc(DocAddress::new(ord as u32, doc))
                    .map_err(runtime_error)?;
                let (title, body, tags) = self.fields.stored(&stored)?;
                for (text, other) in [
                    (body, [title, tags]),
                    (title, [body, tags]),
                    (tags, [title, body]),
                ] {
                    if text.is_empty() {
                        continue;
                    }
                    // Both lists are ordered by byte offset. Skip the actual spans
                    // matched by the query, including readings and synonyms.
                    let found = plan
                        .highlights
                        .evaluate(&self.analyzer, text, &other, false)?;
                    let mut hits = found.matches.into_iter().peekable();
                    for word in self.analyzer.words(text, None)? {
                        while hits.next_if(|m| m.span.end <= word.span.start).is_some() {}
                        if hits.peek().is_none_or(|m| m.span.start >= word.span.end)
                            && !analyzer::stopword(&word.term)
                        {
                            seen.insert(word.term);
                        }
                    }
                }
                for term in seen.drain() {
                    *counts.entry(term).or_default() += 1;
                }
            }
        }
        let mut result: Vec<_> = counts.into_iter().collect();
        result.sort_unstable_by(|(a, na), (b, nb)| nb.cmp(na).then_with(|| a.cmp(b)));
        result.truncate(limit);
        Ok(result)
    }

    /// Stream only the prefix range of the suggestion dictionary. Count live
    /// postings so deleted documents cannot leak words, even before a merge.
    pub fn completions(
        &self,
        prefix: &str,
        limit: usize,
        filters: &Filters,
    ) -> PyResult<Vec<String>> {
        let prefix = normalize(prefix.trim());
        if prefix.is_empty() || limit == 0 || prefix.contains('\0') {
            return Ok(Vec::new());
        }
        let mut prefixes = vec![prefix.clone()];
        if prefix.as_str().is_hiragana() {
            prefixes.push(prefix.to_katakana());
        }
        let primary = prefixes.len();
        prefixes.extend(
            variants::lookups(&prefix, self.variants)
                .iter()
                .map(|s| format!("\x01{s}")),
        );
        let searcher = self.reader.searcher();
        let terms = self.fields.filters(filters);
        let filter = if terms.is_empty() {
            None
        } else {
            let q = BooleanQuery::intersection(terms);
            Some(
                q.weight(EnableScoring::disabled_from_searcher(&searcher))
                    .map_err(runtime_error)?,
            )
        };
        let mut counts = HashMap::<String, u64>::new();
        let mut direct = HashSet::new();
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
            for (i, key) in prefixes.iter().enumerate() {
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
                        if i < primary {
                            direct.insert(display.to_owned());
                        }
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
        let mut candidates: Vec<_> = counts
            .into_iter()
            .filter(|(word, _)| direct.is_empty() || direct.contains(word))
            .collect();
        candidates.sort_unstable_by(|(a, na), (b, nb)| nb.cmp(na).then_with(|| a.cmp(b)));
        Ok(candidates.into_iter().take(limit).map(|(s, _)| s).collect())
    }
}
