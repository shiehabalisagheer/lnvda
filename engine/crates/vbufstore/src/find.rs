//! Attribute matching for findNodeByAttributes.

use regex::Regex;

use crate::text::unit_chars;
use crate::tree::{Id, Tree};

/// How much of an attribute's value the expression sees.
const VALUE_LIMIT: usize = 100;

/// NVDA's ECMAScript expression as one that must match the whole input. Its \b is ASCII only.
pub fn compile(units: &[u16]) -> Option<Regex> {
    let mut pattern = String::from(r"\A(?:");
    let mut chars = unit_chars(units);
    while let Some(c) = chars.next() {
        if c != '\\' {
            pattern.push(c);
            continue;
        }
        match chars.next() {
            Some('b') => pattern.push_str(r"(?-u:\b)"),
            Some(next) => {
                pattern.push('\\');
                pattern.push(next);
            }
            None => return None,
        }
    }
    pattern.push_str(r")\z");
    Regex::new(&pattern).ok()
}

fn escape(out: &mut Vec<u16>, text: &[u16], limit: usize) {
    for &c in text.iter().take(limit) {
        if matches!(c, 0x3a | 0x3b | 0x5c) {
            out.push(0x5c);
        }
        out.push(c);
    }
}

pub fn matches(tree: &Tree, id: Id, names: &[&[u16]], regex: &Regex) -> bool {
    let node = tree.n(id);
    let prefix: Vec<u16> = "parent::".encode_utf16().collect();
    let mut input = Vec::new();
    for &name in names {
        escape(&mut input, name, usize::MAX);
        input.push(u16::from(b':'));
        let value = match (node.parent, name.strip_prefix(prefix.as_slice())) {
            (Some(parent), Some(rest)) => tree.n(parent).attrs.get(rest),
            _ => node.attrs.get(name),
        };
        if let Some(value) = value {
            escape(&mut input, value, VALUE_LIMIT);
        }
        input.push(u16::from(b';'));
    }
    regex.is_match(&unit_chars(&input).collect::<String>())
}
