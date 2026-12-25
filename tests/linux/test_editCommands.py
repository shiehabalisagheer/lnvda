"""Copy, cut, paste, undo, redo and select all are named as their keys go to the program.

Run under the rig:
	nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_editCommands.py
"""

from pathlib import Path

import harness

PRELUDE = r"""
import NVDAHelper  # noqa: F401
import languageHandler

languageHandler.setLanguage("en")
import api
import config
import controlTypes
import core
import inputCore
import keyboardHandler
import queueHandler
import speech
from linuxPlatform import editCommands, ownGui, session
from NVDAObjects.behaviors import Terminal

spoken = []
speech.speakMessage = lambda text, *args, **kwargs: spoken.append(text)
queueHandler.queueFunction = lambda queue, func, *args, _immediate=False, **kwargs: func(*args, **kwargs)
later = []
core.callLater = lambda delay, func, *args, **kwargs: later.append(func)


class Key(keyboardHandler.KeyboardInputGesture):
	def __init__(self, modifiers, key):
		self._modifierNames = list(modifiers)
		self._mainKeyName = key

	modifierNames = property(lambda self: self._modifierNames)
	mainKeyName = property(lambda self: self._mainKeyName)
	_script = None
	script = property(lambda self: self._script)
	isModifier = False
	identifiers = ("kb:test",)


class App:
	appName = "gedit"


class Focus:
	role = controlTypes.Role.EDITABLETEXT
	sleepMode = False
	SLEEP_FULL = "full"
	appModule = App()


class TerminalFocus(Terminal):
	role = controlTypes.Role.TERMINAL
	appModule = App()


focus = Focus()
api.getFocusObject = lambda: focus


def say(*keys):
	spoken.clear()
	editCommands.report(Key(keys[:-1], keys[-1]))
	return list(spoken)
"""


def _run(tmp_path: Path, body: str):
	done = harness.runChild(tmp_path, PRELUDE + body, timeout=60)
	assert done.error is None, f"{done.error}\n{done.stderr[-4000:]}"
	return done.value


def test_eachCommandIsNamedOnWayland(tmp_path: Path):
	"""A Wayland compositor shows a program no new clipboard while another has the keyboard, so copy and
	cut are named, not said as done."""
	assert _run(
		tmp_path,
		"""
ownGui.isWaylandDisplay = lambda: True
result = {
	"copy": say("control", "c"),
	"cut": say("control", "x"),
	"paste": say("control", "v"),
	"undo": say("control", "z"),
	"redo": say("control", "shift", "z"),
	"select all": say("control", "a"),
	"control+y elsewhere": say("control", "y"),
	"control+b": say("control", "b"),
	"alt+c": say("alt", "c"),
	"plain c": say("c"),
}
App.appName = "soffice"
result["control+y in an office program"] = say("control", "y")
""",
	) == {
		"copy": ["copy"],
		"cut": ["cut"],
		"paste": ["paste"],
		"undo": ["undo"],
		"redo": ["redo"],
		"select all": ["select all"],
		"control+y elsewhere": [],
		"control+b": [],
		"alt+c": [],
		"plain c": [],
		"control+y in an office program": ["redo"],
	}


def test_aCopyIsSaidDoneOnlyIfTheClipboardChanged(tmp_path: Path):
	"""On an X display GTK hears of each new clipboard: "copied" once the program took it, nothing if
	it did not."""
	assert _run(
		tmp_path,
		"""
class Watch:
	changes = 0

watch = Watch()
editCommands._clipboardWatch = lambda: watch
result = {"at once": say("control", "c")}
watch.changes += 1
later.pop()()
result["copied"] = list(spoken)
result["cut at once"] = say("control", "x")
later.pop()()
result["nothing cut"] = list(spoken)
""",
	) == {"at once": [], "copied": ["copied"], "cut at once": [], "nothing cut": []}


def test_nothingIsSaidWhereTheKeysMeanSomethingElse(tmp_path: Path):
	"""A terminal, where control+c interrupts; the login screen; command keys already spoken; the
	setting off."""
	assert _run(
		tmp_path,
		"""
ownGui.isWaylandDisplay = lambda: True
result = {}
focus = object.__new__(TerminalFocus)
focus._propertyCache = {}
result["terminal"] = say("control", "c")
focus = Focus()
config.conf["keyboard"]["speakCommandKeys"] = True
result["command keys"] = say("control", "v")
config.conf["keyboard"]["speakCommandKeys"] = False
config.conf["keyboard"]["speakEditCommands"] = False
result["off"] = say("control", "v")
config.conf["keyboard"]["speakEditCommands"] = True
session.isGreeter = lambda: True
result["login screen"] = say("control", "v")
session.isGreeter = lambda: False
result["on"] = say("control", "v")
""",
	) == {"terminal": [], "command keys": [], "off": [], "login screen": [], "on": ["paste"]}


def test_aKeyNvdaLetsThroughIsNamedAndOneItHandlesIsNot(tmp_path: Path):
	"""inputCore names the command only for a key with no script of NVDA's, which goes to the program
	unchanged; browse mode's control+c, NVDA's own copy, is not named again."""
	assert _run(
		tmp_path,
		"""
ownGui.isWaylandDisplay = lambda: True
calls = []
editCommands.report = lambda gesture: calls.append("report")
manager = inputCore.InputManager.__new__(inputCore.InputManager)
manager._captureFunc = None
manager.loggingGesture = False
manager.lastModifierWasInSayAll = False
inputCore.scriptHandler.queueScript = lambda script, gesture: calls.append("NVDA's script")
inputCore.sayAll.SayAllHandler = type("SayAll", (), {"isRunning": staticmethod(lambda: False)})
gesture = Key(["control"], "v")
gesture.speechEffectWhenExecuted = None
gesture.shouldPreventSystemIdle = False
gesture.reportExtra = lambda: None
try:
	manager.executeGesture(gesture)
except inputCore.NoInputGestureAction:
	calls.append("passed on")
gesture._script = lambda gesture: None
manager.executeGesture(gesture)
result = calls
""",
	) == ["report", "passed on", "NVDA's script"]


#: The names NVDA gives control and C, X, V, Z, Y and A in the Arabic layout, and with it after the US
#: layout, as a desktop with both has them.
ARABIC_CHILD = r"""
import NVDAHelper  # noqa: F401
import xkbcommon.xkb as xkb

import keyboardHandler
import languageHandler
import winUser
from linuxPlatform import inputHook
from linuxPlatform.keys import keyMap

languageHandler.setLanguage("en")
context = xkb.Context()
result = {}
for layout, group in (("ara", 0), ("us,ara", 1)):
	keymap = context.keymap_new_from_names(rules="evdev", model="pc105", layout=layout)
	state = keymap.state_new()
	state.update_mask(0, 0, 0, 0, 0, group)
	t = keyMap.Translator(keymap, state)
	inputHook.mapVirtualKeyToChar = t.mapVirtualKeyToChar
	winUser.getKeyNameText = lambda scan, ext: "keyNameText_%02x" % scan
	control = t.translate(29 + 8)
	names = []
	for evdev in (46, 45, 47, 44, 21, 30):
		vk, scan, ext = t.translate(evdev + 8)
		gesture = keyboardHandler.KeyboardInputGesture({(control[0], control[2])}, vk, scan, ext)
		names.append(gesture.identifiers[-1])
	result[layout] = names
"""


def test_theShortcutsAreKnownWithTheArabicLayout(tmp_path: Path):
	"""The Arabic layout has Arabic letters on the keys where the US layout has C, X and the rest; NVDA
	names those keys as the US layout does, as programs take control and them as copy and the rest."""
	done = harness.runChild(tmp_path, ARABIC_CHILD)
	done.assertClean()
	expected = [
		"kb:control+c",
		"kb:control+x",
		"kb:control+v",
		"kb:control+z",
		"kb:control+y",
		"kb:control+a",
	]
	assert done.value == {"ara": expected, "us,ara": expected}
