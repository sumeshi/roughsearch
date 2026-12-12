use std::collections::HashSet;
use std::ops::Range;
use std::path::PathBuf;
use std::sync::LazyLock;

use pyo3::PyResult;
use regex::Regex;
use sudachi::analysis::stateless_tokenizer::StatelessTokenizer;
use sudachi::analysis::{Mode, Tokenize};
use sudachi::config::Config;
use sudachi::dic::dictionary::JapaneseDictionary;
use unicode_normalization::UnicodeNormalization;
use wana_kana::{ConvertJapanese, IsJapaneseChar, IsJapaneseStr};

use crate::runtime_error;

// Extract identifiers before Sudachi can split OAuth2, Node.js, C++ or HTTP/2.
// Match the original bytes so even width-changing normalization preserves offsets.
static IDENTIFIER: LazyLock<Regex> = LazyLock::new(|| {
    let word = "[a-zA-Z0-9_ａ-ｚＡ-Ｚ０-９＿]+";
    Regex::new(&format!(
        r"[.．]?{word}(?:[./．／－-]{word})*(?:[+＋]+|[#＃])?"
    ))
    .unwrap()
});

pub struct Analyzer(JapaneseDictionary);

pub struct Word {
    span: Range<usize>,
    term: String,
    reading: Option<String>,
}

impl Word {
    pub fn variants(&self) -> impl Iterator<Item = &str> {
        std::iter::once(self.term.as_str()).chain(self.reading.as_deref())
    }

    // A single kanji can also find a compound (女 → 女性). Never expand a
    // compound query into individual characters.
    fn index_terms(&self) -> impl Iterator<Item = &str> {
        self.variants().chain(
            self.term
                .matches(|c: char| self.term.len() > c.len_utf8() && c.is_kanji()),
        )
    }
}

fn normalize(text: &str) -> String {
    text.nfkc().collect::<String>().to_lowercase()
}

impl Analyzer {
    pub fn new(resources: PathBuf, dictionary: PathBuf) -> PyResult<Self> {
        let config = Config::new(
            Some(resources.join("sudachi.json")),
            Some(resources),
            Some(dictionary),
        )
        .map_err(runtime_error)?;
        JapaneseDictionary::from_cfg(&config)
            .map(Self)
            .map_err(runtime_error)
    }

    fn japanese(
        &self,
        text: &str,
        mut start: usize,
        end: usize,
        words: &mut Vec<Word>,
    ) -> PyResult<()> {
        let tokenizer = StatelessTokenizer::new(&self.0);
        while start < end {
            // Leave room for Sudachi's input normalization under its 16-bit byte limit.
            let stop = text.floor_char_boundary((start + 16_000).min(end));
            let chunk = &text[start..stop];
            if !chunk.is_ascii() {
                let tokens = tokenizer
                    .tokenize(chunk, Mode::A, false)
                    .map_err(runtime_error)?;
                for token in tokens.iter() {
                    let pos = token.part_of_speech();
                    if !matches!(pos[0].as_str(), "名詞" | "動詞" | "形容詞")
                        || matches!(pos[1].as_str(), "代名詞" | "非自立可能" | "助動詞語幹")
                    {
                        continue;
                    }
                    let term = normalize(token.normalized_form());
                    if term.is_empty() {
                        continue;
                    }
                    let reading = if term.as_str().is_kana() {
                        Some(term.to_katakana().to_romaji())
                    } else if &*token.surface() == token.dictionary_form() {
                        Some(token.reading_form().to_romaji())
                    } else {
                        None
                    };
                    words.push(Word {
                        span: start + token.begin()..start + token.end(),
                        reading: reading.filter(|s| !s.is_empty() && *s != term),
                        term,
                    });
                }
            }
            start = stop;
        }
        Ok(())
    }

    fn words(&self, text: &str) -> PyResult<Vec<Word>> {
        let mut words = Vec::new();
        let mut start = 0;
        for m in IDENTIFIER.find_iter(text) {
            self.japanese(text, start, m.start(), &mut words)?;
            words.push(Word {
                span: m.range(),
                term: normalize(m.as_str()),
                reading: None,
            });
            start = m.end();
        }
        self.japanese(text, start, text.len(), &mut words)?;
        Ok(words)
    }

    pub fn terms(&self, text: &str) -> PyResult<String> {
        let mut terms = String::with_capacity(text.len());
        for word in self.words(text)? {
            for term in word.index_terms() {
                terms.push_str(term);
                terms.push(' ');
            }
        }
        Ok(terms)
    }

    pub fn query(&self, text: &str) -> PyResult<Vec<Word>> {
        let mut words = Vec::new();
        for part in text.split_whitespace() {
            let mut tokens = self.words(part)?;
            if part.is_hiragana() {
                // A kana reading can split differently from the corresponding kanji.
                // Only use the normalized form when one token covers the entire word.
                let span = 0..part.len();
                let term = if tokens.len() == 1 && tokens[0].span == span {
                    tokens.remove(0).term
                } else {
                    part.to_owned()
                };
                words.push(Word {
                    span,
                    term,
                    reading: Some(part.to_katakana().to_romaji()),
                });
            } else {
                words.extend(tokens);
            }
        }
        Ok(words)
    }

    pub fn snippet(&self, text: &str, terms: &HashSet<&str>) -> PyResult<Option<String>> {
        let mut spans = self
            .words(text)?
            .into_iter()
            .filter(|word| word.index_terms().any(|term| terms.contains(term)))
            .map(|word| word.span)
            .filter(|span| !span.is_empty())
            .peekable();
        let Some(first) = spans.peek() else {
            return Ok(None);
        };
        let start = text[..first.start]
            .char_indices()
            .rev()
            .nth(39)
            .map_or(0, |(i, _)| i);
        let end = text[start..]
            .char_indices()
            .nth(180)
            .map_or(text.len(), |(i, _)| start + i)
            .max(first.end);
        let mut html = String::new();
        let mut cursor = start;
        while let Some(mut span) = spans.next_if(|span| span.end <= end) {
            while let Some(next) = spans.next_if(|next| next.start <= span.end && next.end <= end) {
                span.end = span.end.max(next.end);
            }
            html.push_str(&htmlescape::encode_minimal(&text[cursor..span.start]));
            html.push_str("<mark>");
            html.push_str(&htmlescape::encode_minimal(&text[span.start..span.end]));
            html.push_str("</mark>");
            cursor = span.end;
        }
        html.push_str(&htmlescape::encode_minimal(&text[cursor..end]));
        Ok(Some(html))
    }
}
