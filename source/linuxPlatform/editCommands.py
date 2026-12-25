"""Saying the editing commands that pass through NVDA: copy, cut, paste, undo, redo and select all.

Windows programs tell nobody that a shortcut copied something, and neither do Linux ones, so NVDA
names the command as its key goes to the program. The key is not held back: this only queues a
message once NVDA has found no script of its own for the key, which then goes on to the program as
any other key does.

Copy and cut are said as done only where NVDA can see the clipboard change. On an X display GTK
hears of every new owner of the clipboard, so NVDA waits a moment after the key and says "copied" or
"cut" only if the clipboard changed, and nothing if it did not, as when nothing was selected. A
Wayland compositor tells a program of a new clipboard only while one of its windows has the keyboard,
which NVDA's almost never has, so there NVDA names the command ("copy") rather than claim a copy it
cannot see.

Nothing is said where the keys mean something else or the user hears them another way: in a terminal,
where control+c interrupts the program and control+shift+c copies; at the login screen; with "speak
command keys" on, which already names every such key; or with the setting off.
"""

import time

import config
from logHandler import log

#: Milliseconds to wait after control+c or control+x for the program to take the clipboard.
CLIPBOARD_WAIT = 300

#: Programs where control+y redoes, as in Windows. Most Linux programs redo with control+shift+z and
#: give control+y to something else, or to nothing.
REDO_WITH_CONTROL_Y = frozenset(
	{"soffice", "libreoffice", "onlyoffice", "desktopeditors", "wps", "et", "wpp"}
)


def _commands() -> dict[tuple[frozenset[str], str], str]:
	return {
		(frozenset({"control"}), "c"): "copy",
		(frozenset({"control"}), "x"): "cut",
		(frozenset({"control"}), "v"): "paste",
		(frozenset({"control"}), "z"): "undo",
		(frozenset({"control", "shift"}), "z"): "redo",
		(frozenset({"control"}), "y"): "redo",
		(frozenset({"control"}), "a"): "selectAll",
	}


_COMMANDS = _commands()


def commandName(command: str) -> str:
	"""What NVDA says as the command's key goes to the program."""
	return {
		# Translators: Said on Linux as control+c goes to the program, which copies what is selected.
		"copy": pgettext("editCommand", "copy"),
		# Translators: Said on Linux as control+x goes to the program, which cuts what is selected.
		"cut": pgettext("editCommand", "cut"),
		# Translators: Said on Linux as control+v goes to the program, which pastes the clipboard.
		"paste": pgettext("editCommand", "paste"),
		# Translators: Said on Linux as control+z goes to the program, which undoes the last change.
		"undo": pgettext("editCommand", "undo"),
		# Translators: Said on Linux as control+shift+z, or control+y where it redoes, goes to the
		# program, which redoes what was undone.
		"redo": pgettext("editCommand", "redo"),
		# Translators: Said on Linux as control+a goes to the program, which selects everything.
		"selectAll": pgettext("editCommand", "select all"),
	}[command]


def doneName(command: str) -> str:
	"""What NVDA says once it has seen the clipboard change after copy or cut."""
	return {
		# Translators: Said on Linux once the program has put what was selected on the clipboard after
		# control+c.
		"copy": pgettext("editDone", "copied"),
		# Translators: Said on Linux once the program has put what was selected on the clipboard after
		# control+x.
		"cut": pgettext("editDone", "cut"),
	}[command]


class ClipboardWatch:
	"""Counts the new owners of the clipboard that GTK hears of, on an X display."""

	def __init__(self) -> None:
		self.changes = 0
		import gi

		gi.require_version("Gtk", "3.0")
		gi.require_version("Gdk", "3.0")
		from gi.repository import Gdk, Gtk

		self._clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
		if self._clipboard is None:
			raise OSError("GTK has no display")
		self._clipboard.connect("owner-change", self._changed)

	def _changed(self, *_args) -> None:
		self.changes += 1


_watch: ClipboardWatch | None = None
_watchFailed = False


def _clipboardWatch() -> ClipboardWatch | None:
	"""The watch on an X display, or None on a Wayland display or where GTK cannot watch."""
	global _watch, _watchFailed
	if _watch is not None or _watchFailed:
		return _watch
	from linuxPlatform import ownGui

	if ownGui.isWaylandDisplay():
		_watchFailed = True
		return None
	try:
		_watch = ClipboardWatch()
	except (ImportError, ValueError, OSError):
		log.debugWarning("Edit commands: the clipboard cannot be watched", exc_info=True)
		_watchFailed = True
	return _watch


def _isTerminal(obj) -> bool:
	import controlTypes
	from NVDAObjects.behaviors import Terminal

	return obj is not None and (isinstance(obj, Terminal) or obj.role == controlTypes.Role.TERMINAL)


def commandFor(gesture, focus) -> str | None:
	"""The editing command that the key gesture gives the focused program, or None."""
	import keyboardHandler

	if not isinstance(gesture, keyboardHandler.KeyboardInputGesture):
		return None
	key = (frozenset(gesture.modifierNames), gesture.mainKeyName)
	command = _COMMANDS.get(key)
	if command is None:
		return None
	if key[1] == "y":
		appName = getattr(getattr(focus, "appModule", None), "appName", "") or ""
		if appName.lower() not in REDO_WITH_CONTROL_Y:
			return None
	return command


def shouldSpeak() -> bool:
	from linuxPlatform import session

	conf = config.conf["keyboard"]
	return conf["speakEditCommands"] and not conf["speakCommandKeys"] and not session.isGreeter()


def report(gesture) -> None:
	"""Says the editing command of a key that NVDA lets through to the program, if it is one. Called from
	inputCore for each key gesture with no script, so it does as little as it can for every other key."""
	if not shouldSpeak():
		return
	import api

	focus = api.getFocusObject()
	command = commandFor(gesture, focus)
	if command is None or _isTerminal(focus):
		return
	import queueHandler
	import speech

	if command in ("copy", "cut") and (watch := _clipboardWatch()) is not None:
		import core

		before = watch.changes
		pressedAt = time.monotonic()

		def check() -> None:
			if watch.changes != before:
				speech.speakMessage(doneName(command))
			else:
				log.debug(
					f"Edit commands: nothing went to the clipboard {time.monotonic() - pressedAt:.2f} s after {command}"
				)

		core.callLater(CLIPBOARD_WAIT, check)
		return
	queueHandler.queueFunction(queueHandler.eventQueue, speech.speakMessage, commandName(command))
