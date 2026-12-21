//! NVDA's virtual buffer storage behind the VBuf_* C interface that virtualBuffers calls: a Rust
//! port of Linda's C++ library, vbufLinux.cpp over NVDA's vbufBase/storage.cpp (Copyright NVDA
//! contributors, GPL 2), which this fork no longer carries.
//! Every buffer and node handle is looked up before use, and no panic leaves an entry point.

#![allow(non_snake_case)]
#![allow(clippy::missing_safety_doc)]

mod find;
mod panics;
mod stream;
mod text;
mod tree;

use std::collections::HashMap;
use std::ffi::{c_int, c_void};
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};

use stream::{Reader, apply_update, read_fields};
use tree::Tree;

type Handle = *mut c_void;
type Buffer = Arc<Mutex<Tree>>;

#[derive(Default)]
struct Registry {
    last: usize,
    buffers: HashMap<usize, Buffer>,
}

static REGISTRY: LazyLock<Mutex<Registry>> = LazyLock::new(Mutex::default);

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

fn guarded<R>(fallback: R, f: impl FnOnce() -> Option<R>) -> R {
    panics::keep_messages();
    catch_unwind(AssertUnwindSafe(f))
        .ok()
        .flatten()
        .unwrap_or(fallback)
}

fn lookup(handle: Handle) -> Option<Buffer> {
    lock(&REGISTRY).buffers.get(&(handle as usize)).cloned()
}

/// Runs `f` on a live buffer under its lock.
fn with<R>(handle: Handle, fallback: R, f: impl FnOnce(&mut Tree) -> Option<R>) -> R {
    guarded(fallback, || {
        let buffer = lookup(handle)?;
        let mut tree = lock(&buffer);
        f(&mut tree)
    })
}

/// None for a null pointer with a length.
unsafe fn units<'a>(data: *const u16, length: usize) -> Option<&'a [u16]> {
    if length == 0 {
        return Some(&[]);
    }
    if data.is_null() {
        return None;
    }
    // SAFETY: the caller gives `length` units at `data`.
    Some(unsafe { std::slice::from_raw_parts(data, length) })
}

unsafe fn put<T>(out: *mut T, value: T) {
    if !out.is_null() {
        // SAFETY: a non-null out pointer from the caller is writable.
        unsafe { out.write(value) }
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn VBufLinux_create() -> Handle {
    guarded(std::ptr::null_mut(), || {
        let mut registry = lock(&REGISTRY);
        registry.last += 1;
        let id = registry.last;
        registry.buffers.insert(id, Buffer::default());
        Some(id as Handle)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn VBufLinux_destroy(buffer: Handle) {
    guarded((), || {
        // Dropped after the registry's lock is released.
        let removed = lock(&REGISTRY).buffers.remove(&(buffer as usize));
        drop(removed);
        Some(())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBufLinux_build(
    buffer: Handle,
    stream: *const u16,
    length: usize,
) -> c_int {
    let Some(stream) = (unsafe { units(stream, length) }) else {
        return 0;
    };
    with(buffer, 0, |tree| {
        if tree.root.is_some() {
            return None;
        }
        if !read_fields(&mut Reader(stream), tree, None, false) || tree.root.is_none() {
            tree.clear();
            return None;
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBufLinux_update(
    buffer: Handle,
    stream: *const u16,
    length: usize,
) -> c_int {
    let Some(stream) = (unsafe { units(stream, length) }) else {
        return 0;
    };
    with(buffer, 0, |tree| {
        Some(c_int::from(apply_update(tree, stream)))
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBufLinux_buildReplacement(
    buffer: Handle,
    stream: *const u16,
    length: usize,
    docHandle: *mut c_int,
    ID: *mut c_int,
) -> c_int {
    let Some(stream) = (unsafe { units(stream, length) }) else {
        return 0;
    };
    if docHandle.is_null() || ID.is_null() {
        return 0;
    }
    with(buffer, 0, |tree| {
        if tree.root.is_some() {
            return None;
        }
        let mut reader = Reader(stream);
        if reader.op()? != u16::from(b'S') {
            return None;
        }
        let target = (reader.integer(b',')?, reader.integer(b';')?);
        if !read_fields(&mut reader, tree, None, true)
            || !reader.0.is_empty()
            || tree.root.is_none()
        {
            tree.clear();
            return None;
        }
        unsafe {
            put(docHandle, target.0 as c_int);
            put(ID, target.1 as c_int);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn VBufLinux_adopt(
    buffer: Handle,
    replacement: Handle,
    docHandle: c_int,
    ID: c_int,
) -> c_int {
    guarded(0, || {
        if buffer == replacement {
            return None;
        }
        let (target, other) = (lookup(buffer)?, lookup(replacement)?);
        // The only place two buffers are locked, so ordering by handle cannot deadlock.
        let (mut t, mut o) = if (buffer as usize) < (replacement as usize) {
            let t = lock(&target);
            (t, lock(&other))
        } else {
            let o = lock(&other);
            (lock(&target), o)
        };
        let root = t.root?;
        if o.root.is_none() || t.n(root).ident() != Some((docHandle, ID)) {
            return None;
        }
        let path = t.caret_path();
        let (t, o) = (&mut *t, &mut *o);
        std::mem::swap(&mut t.root, &mut o.root);
        std::mem::swap(&mut t.nodes, &mut o.nodes);
        std::mem::swap(&mut t.idents, &mut o.idents);
        std::mem::swap(&mut t.references, &mut o.references);
        t.restore_caret(&path);
        t.clamp_selection();
        o.clamp_selection();
        Some(1)
    })
}

/// The messages of the panics in this library since the last call, as a NUL-terminated string
/// freed with VBufLinux_free, or null when there was none. Each entry point catches its panic and
/// returns its fallback, so this is how the log learns what went wrong.
#[unsafe(no_mangle)]
pub extern "C" fn VBufLinux_takePanics() -> *mut c_void {
    guarded(std::ptr::null_mut(), || {
        let text = panics::take()?;
        let text = std::ffi::CString::new(text.replace('\0', "")).ok()?;
        // SAFETY: text is NUL-terminated; the copy is malloc'd, for VBufLinux_free.
        Some(unsafe { libc::strdup(text.as_ptr()) }.cast())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBufLinux_free(p: *mut c_void) {
    // SAFETY: p is null or came from VBuf_getTextInRange's or VBufLinux_takePanics's malloc.
    unsafe { libc::free(p) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getFieldNodeOffsets(
    buffer: Handle,
    node: u64,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
) -> c_int {
    if startOffset.is_null() || endOffset.is_null() {
        return 0;
    }
    with(buffer, 0, |tree| {
        let (start, end) = tree.offsets(node)?;
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn VBuf_isFieldNodeAtOffset(buffer: Handle, node: u64, offset: c_int) -> c_int {
    with(buffer, 0, |tree| {
        let (start, end) = tree.offsets(node)?;
        Some(c_int::from(
            offset >= 0 && offset < tree.text_length() && offset >= start && offset < end,
        ))
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_locateTextFieldNodeAtOffset(
    buffer: Handle,
    offset: c_int,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
    foundNode: *mut u64,
) -> c_int {
    if foundNode.is_null() {
        return 0;
    }
    unsafe { put(foundNode, 0) };
    with(buffer, 0, |tree| {
        let (node, start, end) = tree.locate_text(offset)?;
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
            put(foundNode, node);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_locateControlFieldNodeAtOffset(
    buffer: Handle,
    offset: c_int,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
    docHandle: *mut c_int,
    ID: *mut c_int,
    foundNode: *mut u64,
) -> c_int {
    if foundNode.is_null() {
        return 0;
    }
    unsafe { put(foundNode, 0) };
    with(buffer, 0, |tree| {
        let (node, start, end) = tree.locate_control(offset)?;
        let (doc, ident) = tree.n(node).ident()?;
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
            put(docHandle, doc);
            put(ID, ident);
            put(foundNode, node);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getControlFieldNodeWithIdentifier(
    buffer: Handle,
    docHandle: c_int,
    ID: c_int,
    foundNode: *mut u64,
) -> c_int {
    if foundNode.is_null() {
        return 0;
    }
    unsafe { put(foundNode, 0) };
    with(buffer, 0, |tree| {
        let node = *tree.idents.get(&(docHandle, ID))?;
        unsafe { put(foundNode, node) };
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getIdentifierFromControlFieldNode(
    buffer: Handle,
    node: u64,
    docHandle: *mut c_int,
    ID: *mut c_int,
) -> c_int {
    with(buffer, 0, |tree| {
        let (doc, ident) = tree.nodes.get(&node)?.ident()?;
        unsafe {
            put(docHandle, doc);
            put(ID, ident);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_findNodeByAttributes(
    buffer: Handle,
    offset: c_int,
    direction: c_int,
    attribs: *const u16,
    attribsLength: usize,
    regexp: *const u16,
    regexpLength: usize,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
    foundNode: *mut u64,
) -> c_int {
    if foundNode.is_null() || startOffset.is_null() || endOffset.is_null() {
        return 0;
    }
    unsafe { put(foundNode, 0) };
    if !(0..=2).contains(&direction) {
        return 0;
    }
    let (Some(attribs), Some(regexp)) =
        (unsafe { (units(attribs, attribsLength), units(regexp, regexpLength)) })
    else {
        return 0;
    };
    with(buffer, 0, |tree| {
        let names: Vec<&[u16]> = attribs
            .split(|&c| matches!(c, 9..=13 | 32))
            .filter(|name| !name.is_empty())
            .collect();
        let regex = find::compile(regexp)?;
        let (node, start, end) = tree.find(offset, direction, |id| {
            find::matches(tree, id, &names, &regex)
        })?;
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
            put(foundNode, node);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getSelectionOffsets(
    buffer: Handle,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
) -> c_int {
    if startOffset.is_null() || endOffset.is_null() {
        return 0;
    }
    with(buffer, 0, |tree| {
        let (start, end) = tree.selection();
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
        }
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn VBuf_setSelectionOffsets(
    buffer: Handle,
    startOffset: c_int,
    endOffset: c_int,
) -> c_int {
    if startOffset < 0 || endOffset < startOffset {
        return 0;
    }
    with(buffer, 0, |tree| {
        let length = tree.text_length();
        tree.selection_start = startOffset.min(length);
        tree.selection_length = endOffset.min(length) - tree.selection_start;
        Some(1)
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn VBuf_getTextLength(buffer: Handle) -> c_int {
    with(buffer, 0, |tree| Some(tree.text_length()))
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getTextInRange(
    buffer: Handle,
    startOffset: c_int,
    endOffset: c_int,
    useMarkup: c_int,
    length: *mut usize,
) -> *mut u16 {
    if length.is_null() {
        return std::ptr::null_mut();
    }
    unsafe { put(length, 0) };
    with(buffer, std::ptr::null_mut(), |tree| {
        let root = tree.root?;
        if startOffset < 0 || startOffset >= endOffset || endOffset > tree.text_length() {
            return None;
        }
        let mut text = Vec::new();
        tree.text_in_range(root, startOffset, endOffset, &mut text, useMarkup != 0);
        if text.is_empty() {
            return None;
        }
        // SAFETY: the allocation holds text.len() units, which are copied into it.
        unsafe {
            let out = libc::malloc(text.len() * 2).cast::<u16>();
            if out.is_null() {
                return None;
            }
            out.copy_from_nonoverlapping(text.as_ptr(), text.len());
            put(length, text.len());
            Some(out)
        }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn VBuf_getLineOffsets(
    buffer: Handle,
    offset: c_int,
    maxLineLength: c_int,
    useScreenLayout: c_int,
    startOffset: *mut c_int,
    endOffset: *mut c_int,
) -> c_int {
    if startOffset.is_null() || endOffset.is_null() {
        return 0;
    }
    with(buffer, 0, |tree| {
        let (start, end) = tree.line_offsets(offset, maxLineLength, useScreenLayout != 0)?;
        unsafe {
            put(startOffset, start);
            put(endOffset, end);
        }
        Some(1)
    })
}
