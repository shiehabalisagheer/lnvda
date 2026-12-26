# What changes in each LNVDA release

What each release of LNVDA changes for the person using it, newest first. NVDA's own changes are in
`user_docs/en/changes.md`, which is NVDA's and not this file.

Each change that a user would notice adds its line, in its own pull request, to the section of the
release it goes into: plain words on what is different, not how the code changed. The release workflow
puts the section whose heading is the release's title, such as `## LNVDA 2026.3.3 Beta 7`, on the
release's page, and stops if that section is missing or has nothing in it.

## LNVDA 2026.3.3 Beta 8

- **Back to the desktop on GNOME:** when you close or minimise the last window, LNVDA says "Desktop",
  where it said nothing. Arrow keys then move among the desktop's icons as before. (#83)
- **Typed words after a correction in the terminal:** with typed words spoken, a word you fix with
  Backspace before ending it is said whole as you end it. Typing "احمج", removing the "ج" and typing
  "د" says "احمد", where it said only "د". What you type at a password prompt is still not spoken. (#84)

## LNVDA 2026.3.3 Beta 7

- **Focus at start on GNOME:** as LNVDA starts in a GNOME 51 session it says the window and control
  that have the focus, where it said nothing until you pressed an arrow key or Super. With no window in
  front it says the overview the session opened with, or "Desktop". (#81)
- **Updating an add-on:** an updated add-on, such as a new version of the Fasih synthesizer, is
  installed at the next restart, where the update could fail and leave the add-on missing, and eSpeak
  speaking, until one more restart. (#80)

## LNVDA 2026.3.3 Beta 6

- **Login screen:** LNVDA speaks on the login screen again, where Beta 5 stayed silent. (#75)
- **Mouse tracking on GNOME:** the package installs LNVDA's GNOME Shell extension, and LNVDA enables it,
  so in a GNOME Wayland session mouse tracking follows the pointer and the pointer can be moved to
  objects. Sign out and back in once after installing. (#79)
- **Overview on GNOME 51:** Super says "Overview, type to search" once and in full, and closing the
  overview says nothing. (#76)
- **Update check on a beta:** a beta tells you of the next beta, where the check showed an error. (#77)
- **Editing commands:** LNVDA says copy, cut, paste, undo, redo and select all as you press their
  shortcuts, also with the Arabic layout. In a Wayland session it names the command, since no other
  program may see the clipboard there. Turn it off with "Speak editing commands such as copy, paste and
  undo" in Keyboard settings. (#78)
