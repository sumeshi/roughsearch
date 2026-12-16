//! Browser bindings for the same tokenizer and direct matcher as the Python module.
//! The Tantivy index and filesystem-dependent Python bindings stay on the host.
use sha2::{Digest, Sha256};
use sudachi::analysis::Mode;
use sudachi::config::Config;
use sudachi::dic::dictionary::JapaneseDictionary;
use sudachi::dic::storage::{Storage, SudachiDicData};
use wasm_bindgen::prelude::*;

#[path = "../../../rust/analyzer.rs"]
#[allow(dead_code)] // Index-only posting and suggestion builders.
mod analyzer;
#[path = "../../../rust/highlight.rs"]
mod highlight;
#[path = "../../../rust/matcher.rs"]
mod matcher;
#[path = "../../../rust/morphology.rs"]
mod morphology;
#[path = "../../../rust/variants.rs"]
mod variants;

use matcher::NativeMatcher;
use morphology::Analyzer;
type AnalysisResult<T> = Result<T, String>;

fn runtime_error(error: impl std::fmt::Display) -> String {
    error.to_string()
}

// SudachiDict Core 20261015. Check the complete file before passing bytes
// to Sudachi's memory-backed dictionary reader.
const SIZE: usize = 202_236_003;
const SHA256: &str = include_str!("../dictionary.sha256");

#[wasm_bindgen]
pub struct Dictionary {
    bytes: Vec<u8>,
    hash: Sha256,
}

#[wasm_bindgen]
impl Dictionary {
    pub fn start() -> Dictionary {
        Dictionary {
            bytes: Vec::with_capacity(SIZE),
            hash: Sha256::new(),
        }
    }

    // Stream chunks straight into the final allocation, avoiding a second
    // 193 MiB copy in JavaScript or in the Wasm heap.
    pub fn append(&mut self, part: &[u8]) -> Result<(), String> {
        if part.len() > SIZE - self.bytes.len() {
            return Err("Invalid dictionary length".into());
        }
        self.hash.update(part);
        self.bytes.extend_from_slice(part);
        Ok(())
    }

    pub fn finish(self) -> Result<Engine, String> {
        if self.bytes.len() != SIZE
            || self
                .hash
                .finalize()
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>()
                != SHA256.trim()
        {
            return Err("Incomplete or incorrect SudachiDict Core".into());
        }
        let cfg = Config::new_embedded().map_err(runtime_error)?;
        let data = SudachiDicData::new(Storage::Owned(self.bytes));
        let dictionary = JapaneseDictionary::from_cfg_storage(&cfg, data).map_err(runtime_error)?;
        Ok(Engine(Analyzer::embedded(dictionary)))
    }
}

#[wasm_bindgen]
pub struct Engine(Analyzer);

#[wasm_bindgen]
impl Engine {
    pub fn analyze(&self, text: &str) -> Result<String, String> {
        let modes = [Mode::A, Mode::B, Mode::C];
        let tokens = modes
            .into_iter()
            .map(|m| self.0.tokens(text, m))
            .collect::<Result<Vec<_>, _>>()?;
        serde_json::to_string(&tokens).map_err(runtime_error)
    }

    pub fn compile(&self, query: &str, mode: &str, fuzzy: bool) -> Result<Query, String> {
        let mode = matcher::Mode::parse(mode, fuzzy)?;
        NativeMatcher::compile(&self.0, query, mode, fuzzy, true).map(Query)
    }
}

#[wasm_bindgen]
pub struct Query(NativeMatcher);

#[wasm_bindgen]
impl Query {
    pub fn inspect(&self, text: &str) -> Result<String, String> {
        let found = self.0.evaluate(text)?;
        let matches = highlight::reasons("text", text, found.matches);
        serde_json::to_string(&(found.score, matches)).map_err(runtime_error)
    }
}
