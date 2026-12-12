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
use wana_kana::{ConvertJapanese, IsJapaneseStr};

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

// Short prefixes have many completions. Index their frequencies directly,
// then use the term dictionary for longer (more selective) prefixes.
pub const EDGE_LIMIT: usize = 6;

#[derive(Clone, Copy)]
pub enum Form {
    Word,
    Reading,
}

impl Form {
    pub fn tag(self) -> &'static str {
        match self {
            Self::Word => "w:",
            Self::Reading => "r:",
        }
    }

    fn index(self, value: &str, terms: &mut String) {
        terms.push_str(self.tag());
        terms.push_str(value);
        terms.push(' ');
        let min = if value.is_ascii() { 2 } else { 1 };
        // char_indices never produces the end offset, excluding the complete word.
        for (end, _) in value.char_indices().take(EDGE_LIMIT + 1).skip(min) {
            terms.push('^');
            terms.push_str(self.tag());
            terms.push_str(&value[..end]);
            terms.push(' ');
        }
    }
}

impl Word {
    pub fn keys(&self) -> impl Iterator<Item = (Form, &str)> {
        std::iter::once((Form::Word, self.term.as_str()))
            .chain(self.reading.as_deref().map(|s| (Form::Reading, s)))
    }

    fn index(&self, terms: &mut String) {
        for (form, text) in self.keys() {
            form.index(text, terms);
        }
        if let Some(kana) = &self.reading {
            Form::Reading.index(&kana.to_romaji(), terms);
        }
    }
}

pub struct Part {
    pub words: Vec<Word>,
    pub gram: Option<String>,
    editing: bool,
}

impl Part {
    pub fn expand(&self, i: usize) -> bool {
        let word = &self.words[i];
        self.editing && i + 1 == self.words.len() && (!word.term.is_ascii() || word.term.len() >= 2)
    }

    fn matches(&self, i: usize, word: &Word) -> bool {
        let input = &self.words[i];
        let matches = |s: &str, q: &str| s == q || (self.expand(i) && s.starts_with(q));
        matches(&word.term, &input.term)
            || word
                .reading
                .as_deref()
                .zip(input.reading.as_deref())
                .is_some_and(|(kana, q)| {
                    if q.is_ascii() {
                        matches(&kana.to_romaji(), q)
                    } else {
                        matches(kana, q)
                    }
                })
    }
}

// Bound infix expansion per character, even for long identifiers.
const MAX_GRAM: usize = 4;

fn gram_allowed(s: &str) -> bool {
    let n = s.chars().count();
    if n == 1 {
        return s.is_kanji();
    }
    let minimum = if s.is_ascii() { 3 } else { 2 };
    (minimum..=MAX_GRAM).contains(&n) && s.chars().all(|c| c.is_alphanumeric() || c == '_')
}

// Keep source byte ranges for highlighting even when normalization changes
// the width of the original text. Never join fragments across whitespace.
fn grams(text: &str, mut emit: impl FnMut(&str, Range<usize>)) {
    for (start, first) in text.char_indices() {
        if !first.is_alphanumeric() && first != '_' {
            continue;
        }
        for (offset, c) in text[start..].char_indices().take(MAX_GRAM) {
            if !c.is_alphanumeric() && c != '_' {
                break;
            }
            let end = start + offset + c.len_utf8();
            let raw = &text[start..end];
            if raw.is_ascii() && raw.len() < 3 {
                continue;
            }
            let gram = normalize(raw);
            if gram_allowed(&gram) {
                emit(&gram, start..end);
            }
        }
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
                // Sudachi marks isolated 認 as a suffix, even during input.
                let single_kanji = chunk.chars().count() == 1 && chunk.is_kanji();
                for token in tokens.iter() {
                    let pos = token.part_of_speech();
                    if !single_kanji
                        && (!matches!(pos[0].as_str(), "名詞" | "動詞" | "形容詞")
                            || matches!(pos[1].as_str(), "代名詞" | "非自立可能" | "助動詞語幹"))
                    {
                        continue;
                    }
                    let term = normalize(token.normalized_form());
                    if term.is_empty() {
                        continue;
                    }
                    let reading = if term.as_str().is_kana() {
                        Some(term.to_katakana())
                    } else if &*token.surface() == token.dictionary_form() {
                        Some(token.reading_form().to_owned())
                    } else {
                        None
                    };
                    words.push(Word {
                        span: start + token.begin()..start + token.end(),
                        reading: reading.filter(|s| s.as_str().is_kana()),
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

    fn indexed_words(&self, text: &str) -> PyResult<Vec<Word>> {
        let mut words = self.words(text)?;
        // Preserve a standalone kana spelling even when Sudachi splits it
        // into particles (にんしょう → に / ん / しょう).
        let mut start = 0;
        let mut tokens = words.iter().peekable();
        let mut extra = Vec::new();
        for chunk in text.split_inclusive(char::is_whitespace) {
            let literal = chunk.trim_end();
            if literal.is_hiragana() {
                while tokens.next_if(|w| w.span.start < start).is_some() {}
                let span = start..start + literal.len();
                let covered = tokens.peek().is_some_and(|w| w.span == span);
                if !covered {
                    extra.push(Word {
                        span,
                        term: literal.to_owned(),
                        reading: Some(literal.to_katakana()),
                    });
                }
            }
            start += chunk.len();
        }
        words.extend(extra);
        Ok(words)
    }

    pub fn terms(&self, text: &str) -> PyResult<String> {
        let mut terms = String::with_capacity(text.len());
        for word in self.indexed_words(text)? {
            word.index(&mut terms);
        }
        grams(text, |gram, _| {
            terms.push_str("g:");
            terms.push_str(gram);
            terms.push(' ');
        });
        Ok(terms)
    }

    pub fn query(&self, text: &str) -> PyResult<Vec<Part>> {
        let mut parts = Vec::new();
        let mut input = text.split_whitespace().peekable();
        while let Some(part) = input.next() {
            let editing = input.peek().is_none() && !text.ends_with(char::is_whitespace);
            let mut words = self.words(part)?;
            let raw = normalize(part);
            if raw.as_str().is_hiragana() {
                // A kana reading can split differently from the corresponding kanji.
                let span = 0..part.len();
                let term = if words.len() == 1 && words[0].span == span {
                    words.remove(0).term
                } else {
                    raw.clone()
                };
                words = vec![Word {
                    span,
                    term,
                    reading: Some(raw.to_katakana()),
                }];
            } else if editing {
                // Keep the unfinished suffix even if it looks like a particle (認証ト).
                let start = words.last().map_or(0, |word| word.span.end);
                let suffix = normalize(&part[start..]);
                if suffix.as_str().is_katakana() || suffix.as_str().is_kanji() {
                    words.push(Word {
                        span: start..part.len(),
                        reading: suffix.as_str().is_katakana().then(|| suffix.clone()),
                        term: suffix,
                    });
                }
            }
            if words.is_empty() {
                continue;
            }
            for word in &mut words {
                if word.term.is_ascii() && word.term.bytes().all(|b| b.is_ascii_alphabetic()) {
                    word.reading = Some(word.term.clone());
                }
            }
            if raw.as_str().is_kanji() && raw.chars().count() == 1 {
                // 認 is a literal prefix, not a request for all readings starting with nin.
                words[0].reading = None;
            }
            let gram = (editing && gram_allowed(&raw)).then_some(raw);
            parts.push(Part {
                words,
                gram,
                editing,
            });
        }
        Ok(parts)
    }

    pub fn snippet(&self, text: &str, parts: &[Part]) -> PyResult<Option<String>> {
        let words = self.indexed_words(text)?;
        let mut ranges = Vec::new();
        for part in parts {
            let start = ranges.len();
            let mut all_matched = true;
            for i in 0..part.words.len() {
                let before = ranges.len();
                ranges.extend(
                    words
                        .iter()
                        .filter(|w| part.matches(i, w))
                        .map(|w| w.span.clone()),
                );
                all_matched &= ranges.len() > before;
            }
            // A gram can straddle a word boundary (証ト in 認証トークン).
            if !all_matched && let Some(gram) = &part.gram {
                let mut literal = Vec::new();
                grams(text, |s, range| {
                    if s == gram {
                        literal.push(range);
                    }
                });
                if !literal.is_empty() {
                    ranges.truncate(start);
                    ranges.extend(literal);
                }
            }
        }
        ranges.retain(|s| !s.is_empty());
        ranges.sort_unstable_by_key(|s| s.start);
        let mut spans = ranges.into_iter().peekable();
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
