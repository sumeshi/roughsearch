use crate::AnalysisResult;
use crate::morphology::{Analyzer, normalize};
use crate::variants;
use std::collections::HashMap;
use std::ops::Range;
use sudachi::analysis::Mode;
use wana_kana::{ConvertJapanese, IsJapaneseStr};

#[derive(Clone)]
pub struct Word {
    pub span: Range<usize>,
    kanji_surface: bool,
    pub term: String,
    pub reading: Option<String>,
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
    pub fn fuzzy_allowed(&self) -> bool {
        (3..=64).contains(&self.term.chars().count())
    }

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
    pub alternatives: Vec<String>,
    pub words: Vec<Word>,
    pub gram: Option<String>,
    pub editing: bool,
}

impl Part {
    pub fn prepare(&mut self, raw: &str, variants: bool) {
        self.alternatives = variants::lookups(raw, variants);
        // Sudachi can split a katakana reading (サトウ / タロウ). Keep
        // literal words, but only match its reading as a continuous run.
        let katakana = raw.is_katakana();
        let split_reading = self.words.len() > 1 && katakana;
        if katakana && (split_reading || self.words[0].reading.as_deref() != Some(raw)) {
            // A single dictionary entry may have a reading that Sudachi splits
            // into several words when typed, e.g. サーチ / キャット.
            self.alternatives.push(format!("r:{raw}"));
        }
        for word in &mut self.words {
            if split_reading || (!variants && word.kanji_surface) {
                word.reading = None;
            }
        }
    }

    pub fn expand(&self, i: usize) -> bool {
        let word = &self.words[i];
        self.editing && i + 1 == self.words.len() && (!word.term.is_ascii() || word.term.len() >= 2)
    }

    pub fn match_kind(&self, i: usize, word: &Word) -> Option<&'static str> {
        let input = &self.words[i];
        if word.term == input.term {
            return Some("exact");
        }
        if self.expand(i) && word.term.starts_with(&input.term) {
            return Some("prefix");
        }
        let q = input.reading.as_deref()?;
        let kana = word.reading.as_deref()?;
        let roman;
        let value = if q.is_ascii() {
            roman = kana.to_romaji();
            &roman
        } else {
            kana
        };
        if value == q {
            Some("reading")
        } else if self.expand(i) && value.starts_with(q) {
            Some("reading_prefix")
        } else {
            None
        }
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
pub fn grams(text: &str, mut emit: impl FnMut(&str, Range<usize>)) {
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

pub struct IndexedText {
    pub terms: String,
    pub sequence: String,
    pub surface: Vec<String>,
    pub tokens: Vec<StoredToken>,
}

// Original byte offsets, normalized term, optional reading and keyword flag.
// Persist all positions (including particles) so phrase and fuzzy searches
// can recover the same spans without running Sudachi again.
pub type StoredToken = (usize, usize, String, Option<String>, bool);

#[derive(Default)]
pub struct Tokens {
    pub words: Vec<Word>,
    pub sequence: Vec<(String, Range<usize>)>,
    pub keyword_count: usize,
}

impl Tokens {
    #[cfg(not(target_arch = "wasm32"))]
    pub fn restore(text: &str, tokens: Vec<StoredToken>, sequence: bool) -> Self {
        let mut result = Self::default();
        for (start, end, term, reading, keep) in tokens {
            if sequence {
                result.sequence.push((term.clone(), start..end));
            }
            if keep {
                result.words.push(Word {
                    span: start..end,
                    term,
                    reading,
                    // Only query words need the script of the original input.
                    kanji_surface: false,
                });
            }
        }
        result.keyword_count = result.words.len();
        Analyzer::add_literals(text, &mut result.words);
        result
    }
}

/// Keep local polarity tied to its subject. A negative statement elsewhere
/// in the document should not by itself boost 「ログインできない」.
pub fn cues(tokens: &[String]) -> Vec<String> {
    let mut keys = Vec::new();
    for i in 1..tokens.len() {
        let word = tokens[i].as_str();
        let next = tokens.get(i + 1).map(String::as_str).unwrap_or("");
        let previous = tokens[i - 1].as_str();
        let negative = matches!(word, "ない" | "なかっ" | "ぬ") || (word == "ませ" && next == "ん");
        let (anchor, polarity) = if negative && matches!(previous, "でき" | "出来") {
            (i - 1, "cannot")
        } else if matches!(word, "できる" | "出来る")
            || (matches!(word, "でき" | "出来") && next == "ます")
        {
            (i, "can")
        } else if negative {
            (i, "negative")
        } else {
            continue;
        };
        if let Some(subject) = tokens[..anchor]
            .iter()
            .rev()
            .find(|s| !matches!(s.as_str(), "が" | "は" | "を"))
        {
            keys.push(format!("i:{polarity}:{subject}"));
        }
    }
    keys
}

pub(crate) fn stopword(term: &str) -> bool {
    matches!(
        term,
        "方法"
            | "教える"
            | "知る"
            | "たい"
            | "こと"
            | "事"
            | "もの"
            | "物"
            | "為る"
            | "する"
            | "下さる"
            | "ください"
            | "出来る"
            | "有る"
            | "いる"
            | "居る"
            | "何"
            | "よう"
            | "ため"
            | "為"
            | "お願い"
            | "仕方"
            | "つい"
            | "です"
            | "ます"
            | "a"
            | "an"
            | "the"
            | "and"
            | "or"
            | "is"
            | "are"
            | "of"
            | "on"
            | "in"
            | "to"
            | "for"
            | "what"
            | "which"
            | "how"
            | "who"
            | "where"
            | "when"
            | "why"
            | "with"
            | "about"
            | "by"
            | "you"
            | "i"
            | "my"
            | "me"
            | "it"
            | "this"
            | "that"
            | "do"
            | "does"
            | "can"
            | "could"
            | "please"
            | "tell"
            | "would"
            | "should"
            | "want"
            | "from"
            | "at"
            | "as"
            | "be"
    )
}

impl Analyzer {
    /// Sequence fields retain particles and punctuation. They are positional,
    /// unlike the bag of words, readings, prefixes and grams used for scoring.
    pub fn surfaces(&self, text: &str) -> AnalysisResult<Vec<String>> {
        let mut tokens = Vec::new();
        self.visit(text, Mode::A, |t| tokens.push(normalize(&text[t.span])))?;
        Ok(tokens)
    }

    pub fn sequence(&self, text: &str) -> AnalysisResult<Vec<(String, Range<usize>)>> {
        let mut words = Vec::new();
        self.visit(text, Mode::A, |t| {
            words.push((normalize(t.normalized), t.span));
        })?;
        Ok(words)
    }

    fn words(
        &self,
        text: &str,
        mut sequence: Option<&mut IndexedText>,
    ) -> AnalysisResult<Vec<Word>> {
        let mut words = Vec::new();
        self.visit(text, Mode::A, |t| {
            if !t.keep && sequence.is_none() {
                return;
            }
            let term = normalize(t.normalized);
            if let Some(seq) = sequence.as_mut() {
                seq.sequence.push_str(&term);
                seq.sequence.push(' ');
                seq.surface.push(normalize(&text[t.span.clone()]));
            }
            if !t.keep || term.is_empty() {
                if let Some(seq) = sequence.as_mut() {
                    seq.tokens
                        .push((t.span.start, t.span.end, term, None, false));
                }
                return;
            }
            let reading = if t.user_entry {
                Some(t.reading.to_katakana())
            } else if term.as_str().is_kana() {
                Some(term.to_katakana())
            } else if !t.reading.is_empty() && &text[t.span.clone()] == t.lemma {
                Some(t.reading.to_katakana())
            } else {
                None
            };
            let reading = reading.filter(|s| s.as_str().is_kana());
            if let Some(seq) = sequence.as_mut() {
                seq.tokens.push((
                    t.span.start,
                    t.span.end,
                    term.clone(),
                    reading.clone(),
                    true,
                ));
            }
            words.push(Word {
                kanji_surface: text[t.span.clone()]
                    .chars()
                    .any(|c| ('一'..='龯').contains(&c)),
                span: t.span,
                term,
                reading,
            });
        })?;
        Ok(words)
    }

    /// Stable term frequency order. The search planner also accounts for IDF.
    pub fn important(&self, text: &str, query: bool) -> AnalysisResult<Vec<(Word, usize)>> {
        let words = if query {
            // Standalone kana in a question can be a reading, e.g. にんしょう.
            self.query(text, false)?
                .into_iter()
                .flat_map(|p| p.words)
                .collect()
        } else {
            self.words(text, None)?
        };
        let mut counts = HashMap::<String, (Word, usize, usize)>::new();
        for (i, w) in words.into_iter().enumerate() {
            if !stopword(&w.term)
                && !(query && w.term.chars().count() == 1 && w.term.as_str().is_hiragana())
            {
                counts.entry(w.term.clone()).or_insert((w, 0, i)).1 += 1;
            }
        }
        let mut result: Vec<_> = counts.into_values().collect();
        result.sort_unstable_by_key(|(_, n, i)| (std::cmp::Reverse(*n), *i));
        Ok(result.into_iter().map(|(w, n, _)| (w, n)).collect())
    }

    pub fn indexed_words(
        &self,
        text: &str,
        sequence: Option<&mut IndexedText>,
    ) -> AnalysisResult<Vec<Word>> {
        let mut words = self.words(text, sequence)?;
        Self::add_literals(text, &mut words);
        Ok(words)
    }

    fn add_literals(text: &str, words: &mut Vec<Word>) {
        // Preserve a standalone kana spelling even when Sudachi splits it
        // into particles (にんしょう → に / ん / しょう).
        let mut start = 0;
        let mut tokens = words.iter().peekable();
        let mut extra = Vec::new();
        for chunk in text.split_inclusive(char::is_whitespace) {
            let literal = chunk.trim_end();
            let kana = literal.is_hiragana();
            if kana || variants::mixed_ime(literal).is_some() {
                while tokens.next_if(|w| w.span.start < start).is_some() {}
                let span = start..start + literal.len();
                let covered = tokens.peek().is_some_and(|w| w.span == span);
                if !covered && (kana || tokens.peek().is_none_or(|w| w.span.start != start)) {
                    extra.push(Word {
                        kanji_surface: false,
                        span,
                        term: normalize(literal),
                        reading: kana.then(|| literal.to_katakana()),
                    });
                }
            }
            start += chunk.len();
        }
        // Search aliases retain their source offsets. Keep the original word
        // and phrase sequence intact for exact queries and public tokenization.
        for word in words.iter() {
            let value = &text[word.span.clone()];
            if !value.is_ascii() || value.len() < 3 {
                continue;
            }
            let mut emit = |a: usize, b: usize| {
                if b - a >= 2 && b - a < value.len() {
                    extra.push(Word {
                        span: word.span.start + a..word.span.start + b,
                        term: value[a..b].to_ascii_lowercase(),
                        reading: None,
                        kanji_surface: false,
                    });
                }
            };
            let bytes = value.as_bytes();
            if value[..2].eq_ignore_ascii_case("0x") && bytes[2..].iter().all(u8::is_ascii_hexdigit)
            {
                emit(2, value.len());
            }
            let mut start = 0;
            for path_part in value.split(['/', '\\']) {
                if path_part.contains(['.', '_', '-']) {
                    emit(start, start + path_part.len());
                }
                start += path_part.len() + 1;
            }
            start = 0;
            for (i, c) in bytes.iter().enumerate() {
                if !c.is_ascii_alphanumeric() {
                    emit(start, i);
                    start = i + 1;
                } else if i > start
                    && c.is_ascii_uppercase()
                    && (bytes[i - 1].is_ascii_lowercase()
                        || (bytes[i - 1].is_ascii_uppercase()
                            && bytes.get(i + 1).is_some_and(u8::is_ascii_lowercase)))
                {
                    emit(start, i);
                    start = i;
                }
            }
            emit(start, value.len());
        }
        words.extend(extra);
    }

    pub fn index_text(
        &self,
        text: &str,
        mut suggest: impl FnMut(&str, &str),
    ) -> AnalysisResult<IndexedText> {
        let mut indexed = IndexedText {
            tokens: Vec::new(),
            sequence: String::with_capacity(text.len()),
            surface: Vec::new(),
            terms: String::with_capacity(text.len()),
        };
        let words = self.indexed_words(text, Some(&mut indexed))?;
        let terms = &mut indexed.terms;
        for word in &words {
            word.index(terms);
            let display = &text[word.span.clone()];
            suggest(&word.term, display);
            if display != word.term {
                let surface = normalize(display);
                if surface != word.term {
                    suggest(&surface, display);
                }
            }
            if let Some(kana) = &word.reading {
                suggest(kana, display);
                suggest(&kana.to_romaji(), display);
            }
        }
        variants::alternatives(&words, |key, span| {
            terms.push_str(&key);
            terms.push(' ');
            suggest(&format!("\x01{key}"), &text[span]);
        });
        for cue in cues(&indexed.surface) {
            terms.push_str(&cue);
            terms.push(' ');
        }
        grams(text, |gram, _| {
            terms.push_str("g:");
            terms.push_str(gram);
            terms.push(' ');
        });
        Ok(indexed)
    }

    pub fn query(&self, text: &str, prefix: bool) -> AnalysisResult<Vec<Part>> {
        let mut parts = Vec::new();
        let mut input = text.split_whitespace().peekable();
        while let Some(part) = input.next() {
            let editing = prefix && input.peek().is_none() && !text.ends_with(char::is_whitespace);
            let mut words = self.words(part, None)?;
            let raw = normalize(part);
            // Preserve the literal tokens of ログインAPI. Only synthesize a
            // whole word when the kana would disappear (にんsh → sh).
            if variants::mixed_ime(&raw).is_some()
                && words
                    .iter()
                    .all(|w| w.span.start > 0 && normalize(&part[w.span.clone()]).is_ascii())
            {
                words = vec![Word {
                    kanji_surface: false,
                    span: 0..part.len(),
                    term: raw.clone(),
                    reading: None,
                }];
            } else if raw.as_str().is_hiragana() {
                // A kana reading can split differently from the corresponding kanji.
                let span = 0..part.len();
                let term = if words.len() == 1 && words[0].span == span {
                    words.remove(0).term
                } else {
                    raw.clone()
                };
                words = vec![Word {
                    kanji_surface: false,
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
                        kanji_surface: suffix.as_str().is_kanji(),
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
                alternatives: Vec::new(),
                words,
                gram,
                editing,
            });
        }
        Ok(parts)
    }
}
