# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2020-2025 NV Access Limited, Leonard de Ruijter, Cary-Rowen, Bill Dengler
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""App module for Visual Studio Code, and for VSCodium, VS Code built from its free sources.

VS Code opens its accessibility help with Alt+F1 and the accessible view with Alt+F2, which GNOME, MATE
and other desktops take for themselves before VS Code sees them, and which a screen reader cannot pass
on, as the desktop takes keys sent to it too. NVDA+Alt+F1 and NVDA+Alt+F2 open the two through VS Code's
command palette instead, which F1 opens and no desktop takes: the command's English name is typed
there, which the palette finds whatever VS Code's display language, and Enter runs it.

NVDA's app module for VS Code on Windows was written against Windows objects; VS Code's windows here
are Chromium's, read as every Electron program's are.
"""

import api
import core
import speech
import ui
from controlTypes import Role, State
from keyboardHandler import KeyboardInputGesture
from linuxPlatform import inputHook
from NVDAObjects import NVDAObject
from scriptHandler import script
from winUser import VK_CONTROL, VK_MENU, VK_SHIFT

from .chromium import AppModule as ChromiumAppModule

#: VS Code's own key for its command palette.
PALETTE_KEY = "f1"
#: The palette's commands, by the English names it shows them by.
ACCESSIBILITY_HELP = "Open Accessibility Help"
ACCESSIBLE_VIEW = "Open Accessible View"
#: Milliseconds between looks for the palette's field after F1, and how many looks before giving up.
PALETTE_LOOK_MS = 50
PALETTE_LOOKS = 40
#: Milliseconds between looks for the command's modifiers to be let go, and how many looks at most.
RELEASE_LOOK_MS = 30
RELEASE_LOOKS = 100
#: Milliseconds the palette is given to show what the typed name matches before Enter runs the first.
FILTER_MS = 400


def _modifierHeld() -> bool:
	"""Whether Alt, Control or Shift is held down."""
	try:
		return any(inputHook.getKeyState(key) & 0x8000 for key in (VK_MENU, VK_CONTROL, VK_SHIFT))
	except NotImplementedError:
		return False


def _isPaletteFocus(obj: NVDAObject | None) -> bool:
	"""Whether obj can be the focus with the palette open: its one-line box, or the command its list
	marks, which Chromium gives the focus while the keys still go to the box.

	The editor, which typing would change, is a multi-line field, and never this."""
	if obj is None:
		return False
	if obj.role == Role.LISTITEM:
		return True
	states = obj.states
	return (
		obj.role in (Role.COMBOBOX, Role.EDITABLETEXT)
		and State.EDITABLE in states
		and State.MULTILINE not in states
	)


class AppModule(ChromiumAppModule):
	# Translators: The category of the commands for Visual Studio Code in the Input Gestures dialog.
	scriptCategory = _("Visual Studio Code")

	@script(
		# Translators: Describes the command that opens VS Code's accessibility help, which VS Code's own
		# Alt+F1 opens where the desktop does not take that key.
		description=_("Opens VS Code's accessibility help, as its own Alt+F1 does"),
		gesture="kb:NVDA+alt+f1",
	)
	def script_accessibilityHelp(self, gesture) -> None:
		self._runCommand(ACCESSIBILITY_HELP)

	@script(
		# Translators: Describes the command that opens VS Code's accessible view, which VS Code's own
		# Alt+F2 opens where the desktop does not take that key.
		description=_("Opens VS Code's accessible view, as its own Alt+F2 does"),
		gesture="kb:NVDA+alt+f2",
	)
	def script_accessibleView(self, gesture) -> None:
		self._runCommand(ACCESSIBLE_VIEW)

	def _runCommand(self, name: str, looks: int = RELEASE_LOOKS) -> None:
		# F1 sent while the command's Alt is still down would be Alt+F1, which the desktop takes.
		if looks > 0 and _modifierHeld():
			core.callLater(RELEASE_LOOK_MS, self._runCommand, name, looks - 1)
			return
		before = api.getFocusObject()
		KeyboardInputGesture.fromName(PALETTE_KEY).send()
		self._typeWhenOpen(before, name, PALETTE_LOOKS)

	def _typeWhenOpen(self, before: NVDAObject | None, name: str, looks: int) -> None:
		focus = api.getFocusObject()
		# The palette must be the new focus: typing into the editor would change the file.
		if focus is not before and _isPaletteFocus(focus):
			if inputHook.sendChars(name):
				core.callLater(FILTER_MS, self._run)
			else:
				# Translators: Said when NVDA could not type a command's name into VS Code's command palette.
				ui.message(_("Could not type in VS Code's command palette"))
			return
		if looks > 0:
			core.callLater(PALETTE_LOOK_MS, self._typeWhenOpen, before, name, looks - 1)
			return
		# Translators: Said when VS Code's command palette, which F1 opens, did not open.
		ui.message(_("VS Code's command palette did not open"))

	def _run(self) -> None:
		if not _isPaletteFocus(api.getFocusObject()):
			return
		# What the palette said as the name was typed is of no use once the command runs.
		speech.cancelSpeech()
		KeyboardInputGesture.fromName("enter").send()
