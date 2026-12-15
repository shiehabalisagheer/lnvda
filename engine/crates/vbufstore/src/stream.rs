//! The render stream and the update batch, as vbufLinux.cpp reads them (see the stream's
//! description there).

use std::collections::HashSet;

use crate::tree::{Id, Tree};

/// Fields nested deeper than this are a malformed stream.
const MAX_NESTING: usize = 4096;

pub struct Reader<'a>(pub &'a [u16]);

impl<'a> Reader<'a> {
    pub fn op(&mut self) -> Option<u16> {
        let (&first, rest) = self.0.split_first()?;
        self.0 = rest;
        Some(first)
    }

    pub fn integer(&mut self, terminator: u8) -> Option<i64> {
        let negative = self.0.first() == Some(&u16::from(b'-'));
        if negative {
            self.0 = &self.0[1..];
        }
        let digits = self
            .0
            .iter()
            .take(18)
            .take_while(|c| (0x30..=0x39).contains(*c))
            .count();
        if digits == 0 || self.0.get(digits) != Some(&u16::from(terminator)) {
            return None;
        }
        let value = self.0[..digits]
            .iter()
            .fold(0i64, |v, &c| v * 10 + i64::from(c - 0x30));
        self.0 = &self.0[digits + 1..];
        Some(if negative { -value } else { value })
    }

    fn string(&mut self) -> Option<&'a [u16]> {
        let length = usize::try_from(self.integer(b':')?).ok()?;
        let data = self.0;
        let (text, rest) = data.split_at_checked(length)?;
        self.0 = rest;
        Some(text)
    }

    fn attributes(&mut self, tree: &mut Tree, node: Option<Id>) -> Option<()> {
        let count = self.integer(b';')?;
        if count < 0 {
            return None;
        }
        for _ in 0..count {
            let (name, value) = (self.string()?, self.string()?);
            if let Some(node) = node {
                tree.set_attribute(node, name.to_vec(), value.to_vec());
            }
        }
        Some(())
    }
}

/// The fields reused so far in one update, and every strict ancestor of one.
#[derive(Default)]
pub struct Reused {
    fields: HashSet<Id>,
    ancestors: HashSet<Id>,
}

impl Reused {
    fn admits(&self, tree: &Tree, node: Id) -> bool {
        if self.fields.contains(&node) || self.ancestors.contains(&node) {
            return false;
        }
        let mut at = tree.n(node).parent;
        while let Some(p) = at.filter(|p| !self.ancestors.contains(p)) {
            if self.fields.contains(&p) {
                return false;
            }
            at = tree.n(p).parent;
        }
        true
    }

    fn add(&mut self, tree: &Tree, node: Id) {
        self.fields.insert(node);
        let mut at = tree.n(node).parent;
        while let Some(p) = at.filter(|&p| self.ancestors.insert(p)) {
            at = tree.n(p).parent;
        }
    }
}

/// What R ops in the subtree being read may reuse. `target` is None when the field its S replaces is
/// not in the buffer, in which case the subtree is read into nothing.
pub struct Reuse<'a> {
    pub buffer: &'a Tree,
    pub target: Option<Id>,
    /// The fields this batch replaces.
    pub invalid: &'a mut Vec<Id>,
    pub reused: &'a mut Reused,
}

impl Reuse<'_> {
    fn node(
        &mut self,
        temp: &mut Tree,
        parent: Id,
        previous: Option<Id>,
        ident: (i32, i32),
    ) -> Option<Id> {
        let existing = *self.buffer.idents.get(&ident)?;
        if !self.buffer.is_strict_descendant(existing, self.target?)
            || !self.reused.admits(self.buffer, existing)
        {
            return None;
        }
        if let Some(i) = self.invalid.iter().position(|&x| x == existing) {
            self.invalid.remove(i);
            return None;
        }
        let reference = temp.add_reference(parent, previous, ident, existing)?;
        self.reused.add(self.buffer, existing);
        Some(reference)
    }
}

struct Level {
    node: Option<Id>,
    previous: Option<Id>,
}

/// Reads C, T and E ops into `tree`. With `reuse`, reads exactly one top-level field, which may hold R
/// ops, and stops after it; without, reads to the end, or with `one_field` one top-level field.
pub fn read_fields(
    reader: &mut Reader,
    tree: &mut Tree,
    mut reuse: Option<Reuse>,
    one_field: bool,
) -> bool {
    let one_field = one_field || reuse.is_some();
    let discard = reuse.as_ref().is_some_and(|r| r.target.is_none());
    let depth = reuse
        .as_ref()
        .and_then(|r| r.target.map(|t| r.buffer.depth(t)))
        .unwrap_or(0);
    let max_levels = MAX_NESTING + 1 - depth.min(MAX_NESTING);
    let mut levels = vec![Level {
        node: None,
        previous: None,
    }];
    let mut read = || -> Option<bool> {
        while let Some(op) = reader.op() {
            if one_field && levels.len() == 1 && op != u16::from(b'C') {
                return Some(false);
            }
            let nested = levels.len() > 1;
            let top = levels.last_mut()?;
            match u8::try_from(op).ok()? {
                b'C' => {
                    let doc = reader.integer(b',')? as i32;
                    let ident = reader.integer(b',')? as i32;
                    let flags = reader.integer(b',')?;
                    let (parent, previous) = (top.node, top.previous);
                    if levels.len() >= max_levels {
                        return Some(false);
                    }
                    let refused = nested && parent.is_none();
                    let node = if discard || refused {
                        None
                    } else {
                        tree.add_control(parent, previous, (doc, ident), flags & 1 != 0)
                    };
                    if let Some(node) = node {
                        tree.set_hidden(node, flags & 2 != 0);
                    }
                    reader.attributes(tree, node)?;
                    if node.is_some() {
                        levels.last_mut()?.previous = node;
                    }
                    levels.push(Level {
                        node,
                        previous: None,
                    });
                }
                b'T' => {
                    let text = reader.string()?;
                    let node = match top.node {
                        Some(parent) if !text.is_empty() => {
                            tree.add_text(parent, top.previous, text)
                        }
                        _ => None,
                    };
                    reader.attributes(tree, node)?;
                    if node.is_some() {
                        top.previous = node;
                    }
                }
                b'R' => {
                    let reuse = reuse.as_mut()?;
                    if !nested {
                        return Some(false);
                    }
                    let doc = reader.integer(b',')? as i32;
                    let ident = reader.integer(b';')? as i32;
                    if let Some(parent) = top.node {
                        top.previous =
                            Some(reuse.node(tree, parent, top.previous, (doc, ident))?);
                    }
                }
                b'E' => {
                    if !nested {
                        return Some(false);
                    }
                    levels.pop();
                    if one_field && levels.len() == 1 {
                        return Some(true);
                    }
                }
                _ => return Some(false),
            }
        }
        Some(!one_field && levels.len() == 1)
    };
    read().unwrap_or(false)
}

/// Applies an update batch: true when every S was applied; false when the batch is malformed, which
/// changes nothing, or when an S named a field the buffer no longer has, which skips that S alone.
pub fn apply_update(tree: &mut Tree, stream: &[u16]) -> bool {
    let mut reader = Reader(stream);
    let mut replacements: Vec<(Id, Tree)> = Vec::new();
    let mut reused = Reused::default();
    let mut invalid = Vec::new();
    let mut all_found = true;
    while let Some(op) = reader.op() {
        if op != u16::from(b'S') {
            return false;
        }
        let (Some(doc), Some(ident)) = (reader.integer(b','), reader.integer(b';')) else {
            return false;
        };
        let target = tree.idents.get(&(doc as i32, ident as i32)).copied();
        invalid.extend(target);
        let mut temp = Tree::default();
        let reuse = Reuse {
            buffer: tree,
            target,
            invalid: &mut invalid,
            reused: &mut reused,
        };
        if !read_fields(&mut reader, &mut temp, Some(reuse), false) {
            return false;
        }
        match target {
            Some(target) => replacements.push((target, temp)),
            None => all_found = false,
        }
    }
    if replacements.is_empty() {
        return all_found;
    }
    // No field may be replaced twice, or inside another replaced field.
    let targets: HashSet<Id> = replacements.iter().map(|r| r.0).collect();
    if targets.len() != replacements.len() {
        return false;
    }
    for &(target, _) in &replacements {
        let mut ancestors = std::iter::successors(tree.n(target).parent, |&p| tree.n(p).parent);
        if ancestors.any(|p| targets.contains(&p)) {
            return false;
        }
    }
    // Only a replacement of the root may carry the root's identifier.
    if let Some(root) = tree.root
        && let Some(ident) = tree.n(root).ident()
        && replacements
            .iter()
            .any(|(t, temp)| *t != root && temp.idents.contains_key(&ident))
    {
        return false;
    }
    tree.clamp_selection();
    let replaced = tree.replace_subtrees(replacements);
    tree.clamp_selection();
    replaced && all_found
}
