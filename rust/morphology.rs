//! One tokenizer for public morphology, indexing, queries and highlighting.
use std::ops::Range;
#[cfg(not(target_arch = "wasm32"))]
use std::path::PathBuf;
use std::sync::{Arc, LazyLock};

use aho_corasick::AhoCorasick;
#[cfg(not(target_arch = "wasm32"))]
use aho_corasick::MatchKind;
#[cfg(not(target_arch = "wasm32"))]
use pyo3::exceptions::PyValueError;
#[cfg(not(target_arch = "wasm32"))]
use pyo3::prelude::*;
use regex::Regex;
use sudachi::analysis::stateless_tokenizer::StatelessTokenizer;
use sudachi::analysis::{Mode, Tokenize};
#[cfg(not(target_arch = "wasm32"))]
use sudachi::config::Config;
use sudachi::dic::dictionary::JapaneseDictionary;
use unicode_normalization::UnicodeNormalization;
use wana_kana::{ConvertJapanese, IsJapaneseStr};

use crate::{AnalysisResult, runtime_error};

// Identify technical names before Sudachi can split OAuth2, C++, Node.js, HTTP/2.
static IDENTIFIER: LazyLock<Regex> = LazyLock::new(|| {
    let word = "[a-zA-Z0-9_ａ-ｚＡ-Ｚ０-９＿]+";
    Regex::new(&format!(
        r"[.．]?{word}(?:[./．／－-]{word})*(?:[+＋]+|[#＃])?"
    ))
    .unwrap()
});

pub fn normalize(text: &str) -> String {
    if text.is_ascii() {
        return text.to_ascii_lowercase();
    }
    if unicode_normalization::is_nfkc_quick(text.chars())
        == unicode_normalization::IsNormalized::Yes
    {
        return text.to_lowercase();
    }
    text.nfkc().collect::<String>().to_lowercase()
}

type Entry = (String, String, String);
struct Lexicon {
    matcher: AhoCorasick,
    entries: Vec<Entry>,
}

#[cfg_attr(
    not(target_arch = "wasm32"),
    pyclass(name = "NativeAnalyzer", frozen, module = "roughsearch._native")
)]
#[derive(Clone)]
pub struct Analyzer {
    dictionary: Arc<JapaneseDictionary>,
    custom: Option<Arc<Lexicon>>,
    #[cfg(not(target_arch = "wasm32"))]
    pub format: String,
}

// Byte positions internally, Unicode code points at the Python boundary.
pub struct Morph<'a> {
    pub span: Range<usize>,
    pub lemma: &'a str,
    pub normalized: &'a str,
    pub pos: &'a str,
    pub subpos: &'a str,
    pub reading: &'a str,
    pub keep: bool,
    pub user_entry: bool,
}

impl Analyzer {
    #[cfg(target_arch = "wasm32")]
    pub fn embedded(dictionary: JapaneseDictionary) -> Self {
        Self {
            dictionary: Arc::new(dictionary),
            custom: None,
        }
    }

    pub fn tokens(&self, text: &str, mode: Mode) -> AnalysisResult<Vec<Token>> {
        let mut result = Vec::new();
        let (mut last, mut offset) = (0, 0);
        self.visit(text, mode, |t| {
            let surface = &text[t.span.clone()];
            let start = offset + text[last..t.span.start].chars().count();
            offset = start + surface.chars().count();
            last = t.span.end;
            let reading = if t.reading.is_empty() {
                surface.to_owned()
            } else {
                t.reading.to_katakana()
            };
            let romaji = if reading.as_str().is_kana() {
                reading.to_romaji()
            } else {
                reading.clone()
            };
            result.push((
                surface.to_owned(),
                t.lemma.to_owned(),
                normalize(t.normalized),
                t.pos.to_owned(),
                t.subpos.to_owned(),
                reading,
                romaji,
                start,
                offset,
            ));
        })?;
        Ok(result)
    }

    fn japanese(
        &self,
        text: &str,
        range: Range<usize>,
        mode: Mode,
        emit: &mut impl FnMut(Morph<'_>),
    ) -> AnalysisResult<()> {
        let tokenizer = StatelessTokenizer::new(self.dictionary.as_ref());
        let mut start = range.start;
        while start < range.end {
            // Leave room for normalization under Sudachi's 16-bit input limit.
            let stop = text.floor_char_boundary((start + 16_000).min(range.end));
            let chunk = &text[start..stop];
            if !chunk.trim().is_empty() {
                let tokens = tokenizer
                    .tokenize(chunk, mode, false)
                    .map_err(runtime_error)?;
                // Sudachi labels isolated 認 as a suffix, even during input.
                let single = chunk.chars().count() == 1 && chunk.is_kanji();
                for t in tokens.iter() {
                    let pos = t.part_of_speech();
                    let span = start + t.begin()..start + t.end();
                    if text[span.clone()].trim().is_empty() {
                        continue;
                    }
                    emit(Morph {
                        span,
                        lemma: t.dictionary_form(),
                        normalized: t.normalized_form(),
                        pos: &pos[0],
                        subpos: &pos[1],
                        reading: t.reading_form(),
                        user_entry: t.dictionary_id() > 0,
                        keep: single
                            || (pos[0] == "接尾辞" && pos[1] == "名詞的")
                            || (matches!(pos[0].as_str(), "名詞" | "動詞" | "形容詞")
                                && !matches!(
                                    pos[1].as_str(),
                                    "代名詞" | "非自立可能" | "助動詞語幹"
                                )),
                    });
                }
            }
            start = stop;
        }
        Ok(())
    }

    fn mixed(
        &self,
        text: &str,
        range: Range<usize>,
        mode: Mode,
        emit: &mut impl FnMut(Morph<'_>),
    ) -> AnalysisResult<()> {
        let mut start = range.start;
        for m in IDENTIFIER.find_iter(&text[range.clone()]) {
            let span = range.start + m.start()..range.start + m.end();
            self.japanese(text, start..span.start, mode, emit)?;
            start = span.end;
            emit(Morph {
                span,
                lemma: m.as_str(),
                normalized: m.as_str(),
                pos: "名詞",
                subpos: "識別子",
                reading: "",
                user_entry: false,
                keep: true,
            });
        }
        self.japanese(text, start..range.end, mode, emit)
    }

    pub fn visit(
        &self,
        text: &str,
        mode: Mode,
        mut emit: impl FnMut(Morph<'_>),
    ) -> AnalysisResult<()> {
        let mut start = 0;
        if let Some(custom) = &self.custom {
            for m in custom.matcher.find_iter(text) {
                self.mixed(text, start..m.start(), mode, &mut emit)?;
                let (surface, reading, normalized) = &custom.entries[m.pattern()];
                emit(Morph {
                    span: m.range(),
                    lemma: surface,
                    normalized,
                    pos: "名詞",
                    subpos: "固有名詞",
                    reading,
                    user_entry: true,
                    keep: true,
                });
                start = m.end();
            }
        }
        self.mixed(text, start..text.len(), mode, &mut emit)
    }
}

pub type Token = (
    String,
    String,
    String,
    String,
    String,
    String,
    String,
    usize,
    usize,
);

#[cfg(not(target_arch = "wasm32"))]
#[pymethods]
impl Analyzer {
    #[new]
    fn new(
        py: Python<'_>,
        dictionary: PathBuf,
        format: String,
        entries: Vec<Entry>,
        compiled: Option<PathBuf>,
    ) -> PyResult<Self> {
        py.detach(move || {
            let mut config = Config::new(None, None, Some(dictionary)).map_err(runtime_error)?;
            if let Some(file) = compiled {
                config.user_dicts.push(file);
            }
            let dictionary =
                Arc::new(JapaneseDictionary::from_cfg(&config).map_err(runtime_error)?);
            let custom = if entries.is_empty() {
                None
            } else {
                let matcher = AhoCorasick::builder()
                    .match_kind(MatchKind::LeftmostLongest)
                    .build(entries.iter().map(|e| e.0.as_str()))
                    .map_err(runtime_error)?;
                Some(Arc::new(Lexicon { matcher, entries }))
            };
            Ok(Self {
                dictionary,
                custom,
                format,
            })
        })
    }

    fn analyze(&self, py: Python<'_>, text: &str, mode: &str) -> PyResult<Vec<Token>> {
        let mode: Mode = mode.parse().map_err(PyValueError::new_err)?;
        py.detach(|| self.tokens(text, mode))
    }

    fn render(&self, py: Python<'_>, text: &str, mode: &str, roman: bool) -> PyResult<String> {
        let mode: Mode = mode.parse().map_err(PyValueError::new_err)?;
        py.detach(|| {
            let mut output = String::new();
            let mut kana = String::new();
            let mut last = 0;
            // Conjugations may straddle Sudachi tokens (作っ + た → tsukutta).
            let flush = |kana: &mut String, output: &mut String| {
                if !kana.is_empty() {
                    output.push_str(&kana.to_romaji());
                    kana.clear();
                }
            };
            self.visit(text, mode, |t| {
                if last < t.span.start {
                    flush(&mut kana, &mut output);
                    output.push_str(&text[last..t.span.start]);
                }
                last = t.span.end;
                if t.reading.is_kana() && !t.reading.is_empty() {
                    if roman {
                        kana.push_str(t.reading);
                    } else {
                        output.push_str(&t.reading.to_katakana());
                    }
                } else {
                    flush(&mut kana, &mut output);
                    output.push_str(&text[t.span]);
                }
            })?;
            flush(&mut kana, &mut output);
            output.push_str(&text[last..]);
            Ok(output)
        })
    }

    fn keywords(&self, py: Python<'_>, text: &str, limit: usize) -> PyResult<Vec<String>> {
        py.detach(|| {
            Ok(self
                .important(text, false)?
                .into_iter()
                .take(limit)
                .map(|(w, _)| w.term)
                .collect())
        })
    }
}
