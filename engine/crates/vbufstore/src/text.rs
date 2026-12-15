//! Character classes and text as storage.cpp sees them: one UTF-16 code unit to a wchar_t.

pub fn is_private(c: u16) -> bool {
    (0xe000..=0xf8ff).contains(&c) || c == 0x200b
}

/// glibc's iswspace in a UTF-8 locale, which leaves out the non-breaking spaces.
pub fn is_space(c: u16) -> bool {
    matches!(c, 9..=13 | 32 | 0x1680 | 0x2000..=0x2006 | 0x2008..=0x200a | 0x2028 | 0x2029 | 0x205f | 0x3000)
}

pub fn append_xml(c: u16, out: &mut Vec<u16>, attribute: bool) {
    let escaped = match c {
        0x22 => "&quot;",
        0x3c => "&lt;",
        0x3e => "&gt;",
        0x26 => "&amp;",
        9 | 10 | 13 | 0x20..=0xd7ff | 0xe000..=0xfffd => return out.push(c),
        _ if attribute => return out.push(0xfffd),
        _ => return out.extend(format!("<unich value=\"{c}\" />").encode_utf16()),
    };
    out.extend(escaped.encode_utf16());
}

/// One char to each unit, with surrogates moved to plane 16 so that each half stays a character.
pub fn unit_chars(units: &[u16]) -> impl Iterator<Item = char> + '_ {
    units.iter().map(|&u| {
        char::from_u32(u32::from(u))
            .or_else(|| char::from_u32(0x10_0000 + u32::from(u)))
            .expect("a scalar value")
    })
}
