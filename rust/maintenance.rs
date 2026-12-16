//! Snapshot statistics and atomic synchronization with an external source.
use crate::{NativeIndex, Row, document_id, query::exact_filter, runtime_error};
use pyo3::{PyResult, exceptions::PyValueError};
use std::collections::HashSet;
use tantivy::{
    DocSet, IndexReader, ReloadPolicy, Searcher, TERMINATED, TantivyDocument,
    schema::{IndexRecordOption, Value},
};

pub type Changes = (usize, usize, usize, usize);
pub type Stats = (u64, usize, usize, u64);

// A merge can unlink old segment files while the pinned searcher is still
// readable. Tantivy reopens those paths to measure size. In that case measure
// the current physical index without advancing the caller's manual snapshot.
fn storage_bytes(snapshot: &Searcher) -> PyResult<u64> {
    let index = snapshot.index();
    let mut searcher = snapshot.clone();
    for _ in 0..3 {
        match searcher.space_usage() {
            Ok(usage) => return Ok(usage.total().get_bytes()),
            Err(error) => {
                let current = index.searchable_segment_ids().map_err(runtime_error)?;
                if searcher
                    .segment_readers()
                    .iter()
                    .all(|s| current.contains(&s.segment_id()))
                {
                    return Err(error.into());
                }
                let reader: IndexReader = index
                    .reader_builder()
                    .reload_policy(ReloadPolicy::Manual)
                    .try_into()
                    .map_err(runtime_error)?;
                searcher = reader.searcher();
            }
        }
    }
    Ok(searcher.space_usage()?.total().get_bytes())
}

impl NativeIndex {
    pub fn statistics(&self) -> PyResult<Stats> {
        let searcher = self.reader.searcher();
        let mut vocabulary = HashSet::new();
        for segment in searcher.segment_readers() {
            for (field, _) in self.fields.term_fields() {
                let inverted = segment.inverted_index(field).map_err(runtime_error)?;
                let mut terms = inverted.terms().range().ge("w:").lt("w;").into_stream()?;
                while terms.advance() {
                    if segment.has_deletes() {
                        let mut postings = inverted
                            .read_postings_from_terminfo(terms.value(), IndexRecordOption::Basic)?;
                        while postings.doc() != TERMINATED && segment.is_deleted(postings.doc()) {
                            postings.advance();
                        }
                        if postings.doc() == TERMINATED {
                            continue;
                        }
                    }
                    vocabulary.insert(terms.key().to_vec());
                }
            }
        }
        Ok((
            searcher.num_docs(),
            vocabulary.len(),
            searcher.segment_readers().len(),
            storage_bytes(&searcher)?,
        ))
    }

    pub fn synchronize(
        &self,
        rows: Vec<Row>,
        deleted_ids: Vec<String>,
        prune: bool,
    ) -> PyResult<Changes> {
        let mut changes = (0, 0, 0, 0);
        self.write(|writer| {
            let searcher = self.reader.searcher();
            let existing = |id: &str| {
                let q = exact_filter(self.fields.id_term(id)?);
                Ok::<_, pyo3::PyErr>(self.top_docs(&searcher, &*q, 1, 0)?.first().map(|r| r.1))
            };
            let mut seen = HashSet::new();
            for row in rows {
                if !seen.insert(row.0.clone()) {
                    return Err(PyValueError::new_err("duplicate document id in sync"));
                }
                if let Some(address) = existing(&row.0)? {
                    let doc: TantivyDocument = searcher.doc(address).map_err(runtime_error)?;
                    let (title, body, tags) = self.fields.stored(&doc)?;
                    let meta = doc
                        .get_all(self.fields.metadata)
                        .filter_map(|value| value.as_str());
                    if title == row.1
                        && body == row.2
                        && tags == row.3
                        && meta.eq(row.4.iter().map(String::as_str))
                    {
                        changes.2 += 1;
                        continue;
                    }
                    changes.1 += 1;
                } else {
                    changes.0 += 1;
                }
                self.upsert(writer, row)?;
            }
            for id in deleted_ids {
                if !seen.insert(id.clone()) {
                    return Err(PyValueError::new_err("duplicate document id in sync"));
                }
                if existing(&id)?.is_some() {
                    writer.delete_term(self.fields.id_term(&id)?);
                    changes.3 += 1;
                }
            }
            if prune {
                for (i, segment) in searcher.segment_readers().iter().enumerate() {
                    for doc in segment.doc_ids_alive() {
                        let id = document_id(&searcher, tantivy::DocAddress::new(i as u32, doc))?;
                        if !seen.contains(&id) {
                            writer.delete_term(self.fields.id_term(&id)?);
                            changes.3 += 1;
                        }
                    }
                }
            }
            Ok(changes.0 + changes.1 + changes.3 > 0)
        })?;
        Ok(changes)
    }
}
