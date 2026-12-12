//! Alternate keys are a fallback for a whole query part. A compound never
//! crosses a gap in the original text. Cap work per starting token.
use crate::analyzer::Word;
use std::ops::Range;
use wana_kana::{ConvertJapanese, IsJapaneseStr};

const MAX_WORDS: usize = 8;
const MAX_KANA_BYTES: usize = 192;

fn fold(input: &str) -> String {
    let roman = input
        .replace("sy", "sh")
        .replace("si", "shi")
        .replace("ty", "ch")
        .replace("ti", "chi")
        .replace("tu", "tsu");
    // An IME accepts nn for ん before a consonant, but anna is あんな.
    let mut out = String::with_capacity(roman.len());
    let mut chars = roman.chars().peekable();
    while let Some(c) = chars.next() {
        if c == 'n'
            && out.ends_with('n')
            && !matches!(chars.peek(), Some('a' | 'i' | 'u' | 'e' | 'o' | 'y'))
        {
            continue;
        }
        if (out.ends_with('o') && matches!(c, 'u' | 'o')) || (out.ends_with('u') && c == 'u') {
            continue;
        }
        out.push(c);
    }
    out
}

fn alias(term: &str) -> Option<&'static str> {
    Some(match term {
        "python" => "パイソン",
        "api" => "エーピーアイ",
        "rust" => "ラスト",
        "javascript" => "ジャバスクリプト",
        "typescript" => "タイプスクリプト",
        "sql" => "エスキューエル",
        "html" => "エイチティーエムエル",
        "http" => "エイチティーティーピー",
        "url" => "ユーアールエル",
        "ai" => "エーアイ",
        _ => return None,
    })
}

pub fn mixed_ime(raw: &str) -> Option<String> {
    let (kana, suffix) = raw.split_at(raw.find(|c: char| c.is_ascii())?);
    (kana.is_kana() && !kana.is_empty() && suffix.bytes().all(|c| c.is_ascii_alphabetic()))
        .then(|| kana.to_romaji() + suffix)
}

fn surname(raw: &str) -> Option<String> {
    raw.contains(['斎', '斉', '齊', '齋'])
        .then(|| format!("k:{}", raw.replace(['斉', '齊', '齋'], "斎")))
}

pub fn lookups(raw: &str, variants: bool) -> Vec<String> {
    let mut keys = Vec::new();
    if variants && let Some(key) = surname(raw) {
        keys.push(key);
    }
    if raw.is_kana() {
        let kana = raw.to_katakana();
        if kana.chars().nth(1).is_some() {
            keys.push(format!("j:{kana}"));
        }
        if variants {
            keys.push(format!("a:{kana}"));
        }
    } else if raw.len() >= 2 && raw.bytes().all(|c| c.is_ascii_alphabetic()) {
        keys.push(format!("j:{raw}"));
        if variants {
            keys.push(format!("v:{}", fold(raw)));
        }
    } else if variants && let Some(roman) = mixed_ime(raw) {
        keys.push(format!("v:{}", fold(&roman)));
    }
    keys
}

/// Emit identical keys for index construction and index-free matching.
pub fn alternatives(words: &[Word], mut emit: impl FnMut(String, Range<usize>)) {
    for (i, first) in words.iter().enumerate() {
        if let Some(key) = surname(&first.term) {
            emit(key, first.span.clone());
        }
        if let Some(kana) = alias(&first.term) {
            emit(format!("a:{kana}"), first.span.clone());
        }
        let Some(kana) = &first.reading else { continue };
        let mut reading = kana.clone();
        let mut roman = kana.to_romaji();
        emit(format!("v:{}", fold(&roman)), first.span.clone());
        let mut span = first.span.clone();
        for next in words.iter().skip(i + 1).take(MAX_WORDS - 1) {
            let Some(suffix) = &next.reading else { break };
            if next.span.start != span.end || reading.len() + suffix.len() > MAX_KANA_BYTES {
                break;
            }
            reading.push_str(suffix);
            roman.push_str(&suffix.to_romaji());
            span.end = next.span.end;
            emit(format!("j:{reading}"), span.clone());
            emit(format!("j:{roman}"), span.clone());
            emit(format!("v:{}", fold(&roman)), span.clone());
        }
    }
}
