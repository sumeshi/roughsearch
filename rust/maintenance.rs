//! Snapshot statistics and atomic synchronization with an external source.
use crate::{NativeIndex, Row, id_at, id_column, runtime_error};
use pyo3::{PyResult, exceptions::PyValueError};
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};
use tantivy::{DocAddress, IndexWriter, Term, query::TermSetQuery};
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

    pub fn remove_terms(&self, writer: &IndexWriter, terms: Vec<Term>) -> PyResult<bool> {
        if terms.is_empty() || self.reader.searcher().num_docs() == 0 {
            return Ok(false);
        }
        if terms.len() == 1 {
            writer.delete_term(terms.into_iter().next().unwrap());
        } else {
            writer
                .delete_query(Box::new(TermSetQuery::new(terms)))
                .map_err(runtime_error)?;
        }
        Ok(true)
    }

    // Keep document order stable and bound the number of expanded documents,
    // including for one large atomic write.
    fn insert_rows(&self, writer: &IndexWriter, rows: impl Iterator<Item = Row>) -> PyResult<()> {
        let mut chunk = Vec::new();
        let mut bytes = 0;
        let flush = |chunk: &mut Vec<Row>| -> PyResult<()> {
            if chunk.len() < 32 {
                for row in chunk.drain(..) {
                    writer
                        .add_document(self.prepare(row)?)
                        .map_err(runtime_error)?;
                }
            } else {
                let docs: Vec<_> = chunk
                    .par_drain(..)
                    .with_min_len(16)
                    .map(|row| self.prepare(row))
                    .collect();
                for doc in docs {
                    writer.add_document(doc?).map_err(runtime_error)?;
                }
            }
            Ok(())
        };
        for row in rows {
            bytes += row.1.len() + row.2.len() + row.3.len();
            chunk.push(row);
            if chunk.len() == 256 || bytes >= 256 * 1024 {
                flush(&mut chunk)?;
                bytes = 0;
            }
        }
        flush(&mut chunk)
    }

    pub fn replace_batch(&self, writer: &IndexWriter, rows: Vec<Row>) -> PyResult<()> {
        // Delete the previous versions together before indexing any replacements.
        let mut last = HashMap::with_capacity(rows.len());
        for (n, row) in rows.iter().enumerate() {
            last.insert(row.0.as_str(), n);
        }
        let terms = last
            .keys()
            .map(|id| self.fields.id_term(id))
            .collect::<PyResult<_>>()?;
        self.remove_terms(writer, terms)?;
        let mut keep = vec![false; rows.len()];
        for n in last.into_values() {
            keep[n] = true;
        }
        self.insert_rows(
            writer,
            rows.into_iter()
                .zip(keep)
                .filter_map(|(row, keep)| keep.then_some(row)),
        )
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
            let segments = searcher.segment_readers();
            let indexes = segments
                .iter()
                .map(|s| s.inverted_index(self.fields.id))
                .collect::<Result<Vec<_>, _>>()
                .map_err(runtime_error)?;
            // ID lookups need neither a relevance score nor a TopDocs collector.
            let existing = |term: &Term| -> PyResult<Option<DocAddress>> {
                for (ord, index) in indexes.iter().enumerate() {
                    if let Some(mut docs) = index.read_postings(term, IndexRecordOption::Basic)? {
                        while docs.doc() != TERMINATED {
                            if !segments[ord].is_deleted(docs.doc()) {
                                return Ok(Some(DocAddress::new(ord as u32, docs.doc())));
                            }
                            docs.advance();
                        }
                    }
                }
                Ok(None)
            };
            let mut remove = Vec::new();
            let mut insert = Vec::new();
            let mut seen = HashSet::new();
            for row in rows {
                if !seen.insert(row.0.clone()) {
                    return Err(PyValueError::new_err("duplicate document id in sync"));
                }
                let term = self.fields.id_term(&row.0)?;
                if let Some(address) = existing(&term)? {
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
                    remove.push(term);
                    changes.1 += 1;
                } else {
                    changes.0 += 1;
                }
                insert.push(row);
            }
            for id in deleted_ids {
                if !seen.insert(id.clone()) {
                    return Err(PyValueError::new_err("duplicate document id in sync"));
                }
                let term = self.fields.id_term(&id)?;
                if existing(&term)?.is_some() {
                    remove.push(term);
                    changes.3 += 1;
                }
            }
            if prune {
                for (i, segment) in searcher.segment_readers().iter().enumerate() {
                    let ids = id_column(&searcher, i as u32)?;
                    for doc in segment.doc_ids_alive() {
                        let id = id_at(&ids, doc)?;
                        if !seen.contains(&id) {
                            remove.push(self.fields.id_term(&id)?);
                            changes.3 += 1;
                        }
                    }
                }
            }
            self.remove_terms(writer, remove)?;
            self.insert_rows(writer, insert.into_iter())?;
            Ok(changes.0 + changes.1 + changes.3 > 0)
        })?;
        Ok(changes)
    }
}
