//! UTC calendar seconds and subsecond digits live in separate fast columns.
// A single nanosecond i64 would restrict timestamps to roughly 1678–2262.
use pyo3::PyResult;
use std::collections::BTreeMap;
use std::fmt::Write;
use tantivy::{SegmentReader, columnar::Column, schema::OwnedValue};

pub type Sort = (String, bool);

fn name(prefix: &str) -> String {
    // Avoid JSON path separators even in user keys containing dots or escapes.
    let mut key = String::with_capacity(prefix.len() * 2);
    for byte in prefix.bytes() {
        write!(key, "{byte:02x}").unwrap();
    }
    key
}

pub fn record(columns: &mut BTreeMap<String, OwnedValue>, range: &str) {
    let Some((prefix, value)) = range.rsplit_once(", ") else {
        return;
    };
    let parts = match value.as_bytes() {
        [b'd', date @ ..] if date.len() == 10 => (date, &[][..]),
        [b't', timestamp @ ..] if timestamp.len() == 28 => timestamp.split_at(19),
        _ => return,
    };
    let digits = |text: &[u8]| {
        text.iter()
            .filter(|b| b.is_ascii_digit())
            .fold(0i64, |n, b| n * 10 + (b - b'0') as i64)
    };
    let seconds = digits(parts.0) * if parts.1.is_empty() { 1_000_000 } else { 1 };
    let key = name(prefix);
    let nanos = digits(parts.1);
    if nanos != 0 {
        columns.insert(format!("{key}n"), OwnedValue::I64(nanos));
    }
    columns.insert(key, OwnedValue::I64(seconds));
}

pub struct Times {
    seconds: Column<i64>,
    nanos: Option<Column<i64>>,
    descending: bool,
}

impl Times {
    pub fn open(segment: &SegmentReader, sort: Option<&Sort>) -> PyResult<Option<Self>> {
        let Some((prefix, descending)) = sort else {
            return Ok(None);
        };
        let key = format!("times.{}", name(prefix.trim_end_matches(", ")));
        let fields = segment.fast_fields();
        let Some(seconds) = fields.column_opt(&key).map_err(crate::runtime_error)? else {
            return Ok(None);
        };
        let nanos = fields
            .column_opt(&format!("{key}n"))
            .map_err(crate::runtime_error)?;
        Ok(Some(Self {
            seconds,
            nanos,
            descending: *descending,
        }))
    }

    pub fn rank(&self, doc: u32) -> u128 {
        let Some(seconds) = self.seconds.first(doc) else {
            return 0;
        };
        let nanos = self
            .nanos
            .as_ref()
            .and_then(|c| c.first(doc))
            .unwrap_or_default();
        let value = ((seconds as u128) << 32) | nanos as u128;
        if self.descending { value } else { !value }
    }
}
