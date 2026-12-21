//! Keeps the message of each panic in this library, for Python to log.
//!
//! The entry points catch every panic and return a fallback, so a panic would otherwise leave its
//! message only on standard error, which the desktop sends to its journal and not to NVDA's log.
//! The default hook still writes it there too.

use std::sync::{Mutex, Once, PoisonError};

/// The most messages kept between two takes; later ones are counted, not kept.
const KEPT: usize = 8;

struct Notes {
    messages: Vec<String>,
    dropped: usize,
}

static NOTES: Mutex<Notes> = Mutex::new(Notes {
    messages: Vec::new(),
    dropped: 0,
});
static HOOK: Once = Once::new();

/// Installs the hook that keeps messages, once. Call it at every entry point, before any panic.
pub(crate) fn keep_messages() {
    HOOK.call_once(|| {
        let previous = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            previous(info);
            let thread = std::thread::current();
            let message = format!("thread '{}' {info}", thread.name().unwrap_or("<unnamed>"));
            let mut notes = NOTES.lock().unwrap_or_else(PoisonError::into_inner);
            if notes.messages.len() < KEPT {
                notes.messages.push(message);
            } else {
                notes.dropped += 1;
            }
        }));
    });
}

/// Every message kept since the last take, one paragraph each, or None when there is none.
pub(crate) fn take() -> Option<String> {
    let mut notes = NOTES.lock().unwrap_or_else(PoisonError::into_inner);
    if notes.messages.is_empty() {
        return None;
    }
    let mut text = std::mem::take(&mut notes.messages).join("\n\n");
    if notes.dropped > 0 {
        text.push_str(&format!("\n\n... and {} more", notes.dropped));
        notes.dropped = 0;
    }
    Some(text)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_caught_panic_is_kept_with_its_message_and_thread() {
        keep_messages();
        let _ = take();
        let caught = std::thread::Builder::new()
            .name("panic probe".into())
            .spawn(|| std::panic::catch_unwind(|| panic!("kept by the hook")).is_err())
            .unwrap()
            .join()
            .unwrap();
        assert!(caught);
        // Other tests may panic at the same time, so only this message is looked for.
        let text = take().unwrap();
        assert!(text.contains("thread 'panic probe' panicked at"), "{text}");
        assert!(text.contains("kept by the hook"), "{text}");
    }
}
