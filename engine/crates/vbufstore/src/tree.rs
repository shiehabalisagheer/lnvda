//! A translation of NVDA's vbufBase/storage.cpp. Nodes are named by ids that are never reused, so a
//! handle that outlives its node is simply not found.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::sync::atomic::{AtomicU64, Ordering};

use crate::text::{append_xml, is_private, is_space};

pub type Id = u64;
pub type Ident = (i32, i32);

static NEXT_NODE: AtomicU64 = AtomicU64::new(1);

pub enum Kind {
    Control(Ident),
    /// Stands in a temporary tree for a field of the buffer that an update reuses.
    Reference(Ident, Id),
    Text(Vec<u16>),
}

pub struct Node {
    pub kind: Kind,
    pub parent: Option<Id>,
    pub prev: Option<Id>,
    pub next: Option<Id>,
    pub first: Option<Id>,
    pub last: Option<Id>,
    pub length: i32,
    pub is_block: bool,
    pub is_hidden: bool,
    pub attrs: BTreeMap<Vec<u16>, Vec<u16>>,
}

impl Node {
    pub fn ident(&self) -> Option<Ident> {
        match self.kind {
            Kind::Control(i) | Kind::Reference(i, _) => Some(i),
            Kind::Text(_) => None,
        }
    }
}

#[derive(Clone, Copy)]
pub enum Dir {
    Forward,
    Back,
    SymmetricalBack,
}

#[derive(Default)]
pub struct Tree {
    pub nodes: HashMap<Id, Node>,
    pub root: Option<Id>,
    pub idents: BTreeMap<Ident, Id>,
    pub references: Vec<Id>,
    pub selection_start: i32,
    pub selection_length: i32,
}

impl Tree {
    pub fn n(&self, id: Id) -> &Node {
        &self.nodes[&id]
    }

    fn m(&mut self, id: Id) -> &mut Node {
        self.nodes.get_mut(&id).expect("linked node")
    }

    pub fn contains(&self, id: Id) -> bool {
        self.nodes.contains_key(&id)
    }

    pub fn text_length(&self) -> i32 {
        self.root.map_or(0, |r| self.n(r).length)
    }

    fn widen(&mut self, mut at: Option<Id>, by: i32) {
        while let Some(a) = at {
            let node = self.m(a);
            node.length = node.length.wrapping_add(by);
            at = node.parent;
        }
    }

    fn can_insert(&self, parent: Option<Id>, previous: Option<Id>) -> bool {
        match (parent, previous) {
            (None, Some(_)) => false,
            (None, None) => self.root.is_none(),
            (Some(p), prev) => {
                self.contains(p)
                    && prev.is_none_or(|q| self.nodes.get(&q).is_some_and(|n| n.parent == Some(p)))
            }
        }
    }

    /// Links a node already in `nodes`, and unlinked, after `previous` in `parent`.
    fn link(&mut self, parent: Option<Id>, previous: Option<Id>, id: Id) {
        let next = match previous {
            Some(q) => self.n(q).next,
            None => parent.and_then(|p| self.n(p).first),
        };
        match parent {
            None => self.root = Some(id),
            Some(p) => {
                if previous.is_none() {
                    self.m(p).first = Some(id);
                }
                if next.is_none() {
                    self.m(p).last = Some(id);
                }
            }
        }
        if let Some(q) = previous {
            self.m(q).next = Some(id);
        }
        if let Some(x) = next {
            self.m(x).prev = Some(id);
        }
        let node = self.m(id);
        (node.parent, node.prev, node.next) = (parent, previous, next);
        let length = node.length;
        self.widen(parent, length);
    }

    fn create(&mut self, kind: Kind, length: i32, is_block: bool) -> Id {
        let id = NEXT_NODE.fetch_add(1, Ordering::Relaxed);
        let node = Node {
            kind,
            parent: None,
            prev: None,
            next: None,
            first: None,
            last: None,
            length,
            is_block,
            is_hidden: false,
            attrs: BTreeMap::new(),
        };
        self.nodes.insert(id, node);
        id
    }

    fn add_field(
        &mut self,
        parent: Option<Id>,
        previous: Option<Id>,
        kind: Kind,
        ident: Ident,
        is_block: bool,
    ) -> Option<Id> {
        if self.idents.contains_key(&ident) || !self.can_insert(parent, previous) {
            return None;
        }
        let id = self.create(kind, 0, is_block);
        self.link(parent, previous, id);
        self.idents.insert(ident, id);
        Some(id)
    }

    pub fn add_control(
        &mut self,
        parent: Option<Id>,
        previous: Option<Id>,
        ident: Ident,
        is_block: bool,
    ) -> Option<Id> {
        self.add_field(parent, previous, Kind::Control(ident), ident, is_block)
    }

    pub fn add_reference(
        &mut self,
        parent: Id,
        previous: Option<Id>,
        ident: Ident,
        target: Id,
    ) -> Option<Id> {
        let id = self.add_field(
            Some(parent),
            previous,
            Kind::Reference(ident, target),
            ident,
            false,
        )?;
        self.references.push(id);
        Some(id)
    }

    pub fn add_text(&mut self, parent: Id, previous: Option<Id>, text: &[u16]) -> Option<Id> {
        if !self.can_insert(Some(parent), previous) {
            return None;
        }
        // Private use characters and zero width spaces are stripped from both ends.
        let start = text.iter().take_while(|&&c| is_private(c)).count();
        let trailing = text.iter().rev().take_while(|&&c| is_private(c)).count();
        let end = (text.len() - trailing).max(start);
        let kept = text[start..end].to_vec();
        let length = kept.len() as i32;
        let id = self.create(Kind::Text(kept), length, false);
        if start > 0 {
            let name = "strippedCharsFromStart".encode_utf16().collect();
            self.m(id)
                .attrs
                .insert(name, start.to_string().encode_utf16().collect());
        }
        self.link(Some(parent), previous, id);
        Some(id)
    }

    pub fn set_hidden(&mut self, id: Id, hidden: bool) {
        self.m(id).is_hidden = hidden;
    }

    pub fn set_attribute(&mut self, id: Id, name: Vec<u16>, value: Vec<u16>) {
        self.m(id).attrs.insert(name, value);
    }

    pub fn is_strict_descendant(&self, node: Id, ancestor: Id) -> bool {
        let mut at = self.n(node).parent;
        while let Some(p) = at {
            if p == ancestor {
                return true;
            }
            at = self.n(p).parent;
        }
        false
    }

    pub fn depth(&self, node: Id) -> usize {
        std::iter::successors(self.n(node).parent, |&p| self.n(p).parent).count()
    }

    fn unlink(&mut self, id: Id, remove_descendants: bool) -> bool {
        if !self.contains(id) || (self.root == Some(id) && !remove_descendants) {
            return false;
        }
        let node = self.n(id);
        let (parent, prev, next, first, last, length) = (
            node.parent,
            node.prev,
            node.next,
            node.first,
            node.last,
            node.length,
        );
        if (remove_descendants || first.is_none()) && length > 0 {
            self.widen(parent, -length);
        }
        // Children kept take the node's place among its siblings.
        let head = if remove_descendants { None } else { first };
        let tail = if remove_descendants { None } else { last };
        if let Some(x) = next {
            self.m(x).prev = tail.or(prev);
        } else if let Some(p) = parent {
            self.m(p).last = tail.or(prev);
        }
        if let Some(q) = prev {
            self.m(q).next = head.or(next);
        } else if let Some(p) = parent {
            self.m(p).first = head.or(next);
        }
        if !remove_descendants {
            let mut child = first;
            while let Some(c) = child {
                self.m(c).parent = parent;
                child = self.n(c).next;
            }
            if let Some(c) = first {
                self.m(c).prev = prev;
            }
            if let Some(c) = last {
                self.m(c).next = next;
            }
        }
        if self.root == Some(id) {
            self.root = None;
        }
        true
    }

    /// The node and all beneath it, parents before children.
    fn subtree(&self, id: Id) -> Vec<Id> {
        let mut all = vec![id];
        let mut i = 0;
        while i < all.len() {
            let mut child = self.n(all[i]).first;
            while let Some(c) = child {
                all.push(c);
                child = self.n(c).next;
            }
            i += 1;
        }
        all
    }

    fn delete(&mut self, id: Id) {
        if let Some(node) = self.nodes.remove(&id)
            && let Some(ident) = node.ident()
        {
            self.idents.remove(&ident);
        }
    }

    fn remove(&mut self, id: Id, remove_descendants: bool) -> bool {
        // The children are listed before unlinking, which leaves them linked beneath a removed node.
        if !self.contains(id) {
            return false;
        }
        let doomed = if remove_descendants {
            self.subtree(id)
        } else {
            vec![id]
        };
        if !self.unlink(id, remove_descendants) {
            return false;
        }
        for d in doomed {
            self.delete(d);
        }
        true
    }

    pub fn clear(&mut self) {
        *self = Tree::default();
    }

    pub fn offset_of(&self, id: Id) -> i32 {
        let mut offset = 0i32;
        let mut at = Some(id);
        while let Some(a) = at {
            let mut p = self.n(a).prev;
            while let Some(q) = p {
                offset = offset.wrapping_add(self.n(q).length);
                p = self.n(q).prev;
            }
            at = self.n(a).parent;
        }
        offset
    }

    pub fn offsets(&self, id: Id) -> Option<(i32, i32)> {
        let node = self.nodes.get(&id)?;
        let start = self.offset_of(id);
        Some((start, start.wrapping_add(node.length)))
    }

    /// The text field holding `offset`, with its start and end.
    pub fn locate_text(&self, offset: i32) -> Option<(Id, i32, i32)> {
        if offset < 0 || offset >= self.text_length() {
            return None;
        }
        let (mut at, mut relative) = (self.root?, offset);
        while !matches!(self.n(at).kind, Kind::Text(_)) {
            let mut child = self.n(at).first;
            loop {
                let c = child?;
                if relative < self.n(c).length {
                    at = c;
                    break;
                }
                relative -= self.n(c).length;
                child = self.n(c).next;
            }
        }
        let start = offset - relative;
        Some((at, start, start + self.n(at).length))
    }

    /// The control field holding `offset`, with its start and end.
    pub fn locate_control(&self, offset: i32) -> Option<(Id, i32, i32)> {
        let (text, mut start, _) = self.locate_text(offset)?;
        let mut p = self.n(text).prev;
        while let Some(q) = p {
            start -= self.n(q).length;
            p = self.n(q).prev;
        }
        let parent = self.n(text).parent?;
        Some((parent, start, start + self.n(parent).length))
    }

    /// The next node in a walk of the tree, and how far its start is from that of `from`.
    fn step(&self, from: Id, dir: Dir, limit: Option<Id>) -> Option<(Id, i32)> {
        let node = self.n(from);
        let (to, relative) = match dir {
            Dir::Forward => {
                if let Some(c) = node.first {
                    (c, 0)
                } else {
                    let mut at = from;
                    while self.n(at).next.is_none() {
                        let p = self.n(at).parent?;
                        if Some(p) == limit {
                            return None;
                        }
                        at = p;
                    }
                    (self.n(at).next?, node.length)
                }
            }
            Dir::Back => {
                if let Some(mut at) = node.prev {
                    if Some(at) == limit {
                        return None;
                    }
                    while let Some(c) = self.n(at).last.filter(|&c| Some(c) != limit) {
                        at = c;
                    }
                    (at, -self.n(at).length)
                } else {
                    (node.parent?, 0)
                }
            }
            Dir::SymmetricalBack => {
                if let Some(c) = node.last {
                    (c, node.length - self.n(c).length)
                } else {
                    let mut at = from;
                    while self.n(at).prev.is_none() {
                        let p = self.n(at).parent?;
                        if Some(p) == limit {
                            return None;
                        }
                        at = p;
                    }
                    let to = self.n(at).prev?;
                    (to, -self.n(to).length)
                }
            }
        };
        if Some(to) == limit {
            None
        } else {
            Some((to, relative))
        }
    }

    fn markup_tag(&self, id: Id) -> &'static str {
        match self.n(id).kind {
            Kind::Control(_) => "control",
            Kind::Reference(..) => "reference",
            Kind::Text(_) => "text",
        }
    }

    fn opening_tag(&self, id: Id, start: i32, end: i32, out: &mut Vec<u16>) {
        let node = self.n(id);
        let mut head = format!("<{} ", self.markup_tag(id));
        if let Some((doc, ident)) = node.ident() {
            head.push_str(&format!(
                "controlIdentifier_docHandle=\"{doc}\" controlIdentifier_ID=\"{ident}\" "
            ));
        }
        let (mut children, mut controls) = (0, 0);
        let mut child = node.first;
        while let Some(c) = child {
            children += 1;
            if self.n(c).length > 0 && self.n(c).first.is_some() {
                controls += 1;
            }
            child = self.n(c).next;
        }
        let index = std::iter::successors(node.prev, |&q| self.n(q).prev).count();
        let after = std::iter::successors(node.next, |&q| self.n(q).next).count();
        head.push_str(&format!(
			"_startOfNode=\"{}\" _endOfNode=\"{}\" _offsetFromStartOfNode=\"{start}\" _offsetFromEndOfNode=\"{}\" isBlock=\"{}\" isHidden=\"{}\" _childcount=\"{children}\" _childcontrolcount=\"{controls}\" _indexInParent=\"{index}\" _parentChildCount=\"{}\" ",
			i32::from(start == 0),
			i32::from(end >= node.length),
			(node.length - end).max(0),
			i32::from(node.is_block),
			i32::from(node.is_hidden),
			1 + index + after,
		));
        out.extend(head.encode_utf16());
        for (name, value) in &node.attrs {
            out.extend(name.iter().map(|&c| {
                if c == u16::from(b' ') {
                    u16::from(b'_')
                } else {
                    c
                }
            }));
            out.extend("=\"".encode_utf16());
            for &c in value {
                append_xml(c, out, true);
            }
            out.extend("\" ".encode_utf16());
        }
        out.push(u16::from(b'>'));
    }

    pub fn text_in_range(&self, id: Id, start: i32, end: i32, out: &mut Vec<u16>, markup: bool) {
        let node = self.n(id);
        let text = match &node.kind {
            Kind::Text(t) => Some(t),
            _ => None,
        };
        if text.is_none() && node.length == 0 {
            return;
        }
        if markup {
            self.opening_tag(id, start, end, out);
        }
        if let Some(t) = text {
            let part = &t[start as usize..end as usize];
            if markup {
                for &c in part {
                    append_xml(c, out, false);
                }
            } else {
                out.extend_from_slice(part);
            }
        } else {
            let mut at = 0;
            let mut child = node.first;
            while let Some(c) = child {
                let length = self.n(c).length;
                if at + length > start && end > at {
                    self.text_in_range(c, start.max(at) - at, (end - at).min(length), out, markup);
                }
                at += length;
                child = self.n(c).next;
            }
        }
        if markup {
            out.extend(format!("</{}>", self.markup_tag(id)).encode_utf16());
        }
    }

    /// direction: 0 forward, 1 back, 2 up.
    pub fn find(
        &self,
        offset: i32,
        direction: i32,
        matches: impl Fn(Id) -> bool,
    ) -> Option<(Id, i32, i32)> {
        let length = self.n(self.root?).length;
        if offset >= length {
            return None;
        }
        let (mut at, mut start, _) = match offset {
            -1 => (self.root?, 0, length),
            0.. => self.locate_text(offset)?,
            _ => return None,
        };
        let visible = |id: Id| !self.n(id).is_hidden && matches(id);
        if direction == 2 {
            loop {
                while let Some(q) = self.n(at).prev {
                    at = q;
                    start -= self.n(q).length;
                }
                at = self.n(at).parent?;
                let end = start + self.n(at).length;
                if visible(at) {
                    return Some((at, start, end));
                }
            }
        }
        let dir = if direction == 0 {
            Dir::Forward
        } else {
            Dir::Back
        };
        let mut skipped = false;
        while let Some((to, relative)) = self.step(at, dir, None) {
            at = to;
            start += relative;
            let end = start + self.n(at).length;
            if self.n(at).length > 0 && visible(at) {
                // Going back, the first field containing the offset, and any starting at it, are passed.
                if direction == 1
                    && (start == offset || (!skipped && start < offset && end > offset))
                {
                    skipped = true;
                    continue;
                }
                return Some((at, start, end));
            }
        }
        None
    }

    fn leaf_text(&self, id: Id) -> Option<&[u16]> {
        let node = self.n(id);
        match &node.kind {
            Kind::Text(t) if node.length > 0 => Some(t),
            _ => None,
        }
    }

    pub fn line_offsets(
        &self,
        offset: i32,
        max_length: i32,
        screen_layout: bool,
    ) -> Option<(i32, i32)> {
        if offset < 0 || offset >= self.text_length() {
            return None;
        }
        let (first_node, first_start, first_end) = self.locate_text(offset)?;
        let mut breaks = BTreeSet::new();
        let mut limit = self.n(first_node).parent;
        while let Some(l) = limit.filter(|&l| !self.n(l).is_block) {
            limit = self.n(l).parent;
        }
        let hard_break = |t: &[u16], i: usize| {
            (t[i] == 13 && (i + 1 >= t.len() || t[i + 1] != 10)) || t[i] == 10
        };

        let (mut at, mut start, mut end) = (first_node, first_start, first_end);
        let mut relative = (offset - first_start) as usize;
        let mut line_end = first_end;
        loop {
            breaks.insert(start);
            breaks.insert(end);
            if let Some(t) = self.leaf_text(at) {
                line_end = end;
                let mut space = false;
                let mut found = false;
                for i in relative..t.len() {
                    if hard_break(t, i) {
                        line_end = start + i as i32 + 1;
                        found = true;
                        break;
                    }
                    if is_space(t[i]) {
                        space = true;
                    } else {
                        if space {
                            breaks.insert(start + i as i32);
                        }
                        space = false;
                    }
                }
                if found {
                    break;
                }
            }
            let Some((to, step)) = self.step(at, Dir::Forward, limit) else {
                break;
            };
            // Without screen layout a line does not pass into another control field.
            if (!screen_layout && self.n(to).first.is_some()) || self.n(to).is_block {
                break;
            }
            at = to;
            start += step;
            end = start + self.n(at).length;
            relative = 0;
        }

        (at, start, end) = (first_node, first_start, first_end);
        relative = (offset - first_start) as usize;
        let mut line_start = first_start;
        loop {
            breaks.insert(start);
            breaks.insert(end);
            if let Some(t) = self.leaf_text(at) {
                line_start = start;
                let mut space = false;
                let mut found = false;
                for i in (0..relative).rev() {
                    if hard_break(t, i) {
                        line_start = start + i as i32 + 1;
                        found = true;
                        break;
                    }
                    if is_space(t[i]) {
                        if !space {
                            breaks.insert(start + i as i32 + 1);
                        }
                        space = true;
                    } else {
                        space = false;
                    }
                }
                if found {
                    break;
                }
            }
            let bound = if screen_layout {
                limit
            } else {
                self.n(at).parent
            };
            let Some((to, step)) = self.step(at, Dir::SymmetricalBack, bound) else {
                break;
            };
            if self.n(to).is_block {
                break;
            }
            at = to;
            start += step;
            end = start + self.n(at).length;
            relative = self.n(at).length as usize;
        }

        if max_length > 0 {
            let mut real = BTreeSet::from([line_start, line_end]);
            let (mut i, mut count) = (line_start, 0);
            while i < line_end {
                if count == max_length {
                    if let Some(&possible) = breaks.range(..=i).next_back()
                        && possible > i.saturating_sub(max_length)
                    {
                        i = possible;
                    }
                    real.insert(i);
                    count = 0;
                }
                i += 1;
                count += 1;
            }
            line_end = *real.range(offset + 1..).next()?;
            line_start = *real.range(..=offset).next_back()?;
        }
        Some((line_start, line_end))
    }

    pub fn selection(&self) -> (i32, i32) {
        let end = self
            .selection_start
            .wrapping_add(self.selection_length)
            .min(self.text_length());
        (self.selection_start.max(0), end)
    }

    pub fn clamp_selection(&mut self) {
        let length = self.text_length();
        let last = if length > 0 { length - 1 } else { 0 };
        self.selection_start = self.selection_start.max(0);
        if self.selection_start > last {
            self.selection_start = last;
            self.selection_length = 0;
        } else if self.selection_length < 0 || self.selection_length > length - self.selection_start
        {
            self.selection_length = (length - self.selection_start).max(0);
        }
    }

    /// The caret's offset into each of its fields, from the root down.
    pub fn caret_path(&self) -> Vec<(Ident, i32)> {
        let mut path = Vec::new();
        if self.text_length() <= 0 {
            return path;
        }
        if let Some((field, start, _)) = self.locate_control(self.selection_start) {
            let mut relative = self.selection_start - start;
            let mut at = Some(field);
            while let Some(f) = at {
                if let Some(ident) = self.n(f).ident() {
                    path.push((ident, relative));
                }
                let mut p = self.n(f).prev;
                while let Some(q) = p {
                    relative += self.n(q).length;
                    p = self.n(q).prev;
                }
                at = self.n(f).parent;
            }
        }
        path.reverse();
        path
    }

    /// Puts the caret back relative to the deepest field of `path` that is still where it was.
    pub fn restore_caret(&mut self, path: &[(Ident, i32)]) {
        let (mut deepest, mut relative) = (None, 0);
        for &(ident, offset) in path {
            let Some(&field) = self.idents.get(&ident) else {
                break;
            };
            if self.n(field).parent != deepest {
                break;
            }
            deepest = Some(field);
            relative = offset;
        }
        if let Some((field, (start, _))) = deepest.and_then(|d| Some((d, self.offsets(d)?))) {
            self.selection_start = start + relative.min((self.n(field).length - 1).max(0));
        }
    }

    /// Replaces each target field with its temporary tree. The targets are disjoint.
    pub fn replace_subtrees(&mut self, replacements: Vec<(Id, Tree)>) -> bool {
        let path = self.caret_path();
        // Oldest target first. storage.cpp orders them by address, which decides who keeps an
        // identifier that two of them bring; creation order makes that the same on every run.
        let mut replacements = replacements;
        replacements.sort_by_key(|r| r.0);
        // Reused fields move into the temporary trees first, last reference first so that each
        // previous sibling is still in place. Their identifiers stay in this buffer's map.
        for (_, temp) in &mut replacements {
            for reference in std::mem::take(&mut temp.references).into_iter().rev() {
                let node = temp.n(reference);
                let (parent, previous, Kind::Reference(_, target)) =
                    (node.parent, node.prev, &node.kind)
                else {
                    continue;
                };
                let target = *target;
                temp.remove(reference, true);
                let moved = self.subtree(target);
                self.unlink(target, true);
                for id in moved {
                    if let Some(node) = self.nodes.remove(&id) {
                        temp.nodes.insert(id, node);
                    }
                }
                temp.link(parent, previous, target);
            }
        }
        let mut good = true;
        let mut spliced = Vec::new();
        for (target, mut temp) in replacements {
            let Some((parent, previous)) = self.nodes.get(&target).map(|n| (n.parent, n.prev))
            else {
                good = false;
                continue;
            };
            if !self.remove(target, true) {
                good = false;
                continue;
            }
            let Some(root) = temp.root else { continue };
            if !self.can_insert(parent, previous) {
                good = false;
                continue;
            }
            self.nodes.extend(temp.nodes.drain());
            self.link(parent, previous, root);
            spliced.push(temp.idents);
        }
        // Identifiers are recorded once every tree is in, as one may move between them.
        for idents in spliced {
            for (ident, id) in idents {
                if let Some(&existing) = self.idents.get(&ident) {
                    good = false;
                    if !self.remove(existing, false) {
                        continue;
                    }
                }
                self.idents.insert(ident, id);
            }
        }
        if !path.is_empty() {
            self.restore_caret(&path);
        }
        good
    }
}
