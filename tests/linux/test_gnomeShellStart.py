"""What has the focus as LNVDA starts in a GNOME 51 Wayland session: the window a program has active, the
overview the session opens with, or the empty desktop.

The states are those GNOME Shell 51.0 gave headless, with a GTK 4 dialog (zenity) open, read through
AT-SPI as LNVDA started: once the overview closes and the dialog has the keyboard, the shell's stage still
says it is active, beside the dialog; as the session starts, no window is active and the stage says it has
the focus. Run under the rig:

	nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeShellStart.py
"""

from pathlib import Path

import harness

PRELUDE = r"""
import NVDAHelper  # noqa: F401
import languageHandler

languageHandler.setLanguage("en")
from linuxPlatform import displayServer
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import Node
from linuxPlatform.wine import arbitrator as wineArbitrator

shell = Node(":1.10", handler.ROOT_PATH, None)
stage = Node(":1.10", "/org/a11y/atspi/accessible/1", None)
panel = Node(":1.10", "/org/a11y/atspi/accessible/2", None)
zenity = Node(":1.52", handler.ROOT_PATH, None)
dialog = Node(":1.52", "/org/gnome/Zenity/a11y/dialog", None)
entry = Node(":1.52", "/org/gnome/Zenity/a11y/entry", None)
STATES = {}


class FakeClient:
	def states(self, node):
		return frozenset(STATES.get(node, ()))

	def children(self, node, limit=None):
		return {shell: [stage], stage: [panel], zenity: [dialog], dialog: [entry]}.get(node, [])

	def toolkit(self, node):
		return "clutter" if node.busName == shell.busName else "GTK"

	def role(self, node):
		return {stage: "window", dialog: "dialog", entry: "text", panel: "panel"}.get(node, "application")

	def firstMatchWithState(self, node, state, limit=None):
		for child in self.children(node):
			if state in self.states(child) and "showing" in self.states(child):
				return child
			found = self.firstMatchWithState(child, state)
			if found is not None:
				return found
		return None

	def isHung(self, busName):
		return False


handler.client = lambda: FakeClient()
handler.applications = lambda: [shell, zenity]
displayServer.kind = lambda: "wayland"
wineArbitrator.shouldSuppressAtspiNode = lambda node: False


def found():
	handler._setForeground(None)
	window = handler._scanForActiveWindow()
	focus = handler._searchFocusIn(window) if window is not None else None
	names = {stage: "stage", panel: "panel", dialog: "dialog", entry: "entry", None: None}
	return [names[window], names[focus]]
"""


def _run(tmp_path: Path, body: str):
	done = harness.runChild(tmp_path, PRELUDE + body, timeout=60)
	assert done.error is None, f"{done.error}\n{done.stderr[-4000:]}"
	return done.value


def test_aProgramsActiveWindowIsTheFocusThoughTheShellsStageStillSaysItIsActive(tmp_path: Path):
	value = _run(
		tmp_path,
		r"""
result = {}
# The overview has closed and the dialog has the keyboard; the stage keeps "active".
STATES.update({
	stage: {"active", "focusable", "focused", "showing"},
	panel: {"focusable", "focused"},
	dialog: {"active", "showing"},
	entry: {"focusable", "focused", "showing"},
})
result["dialog in front"] = found()
# The overview is open: the stage alone is active, and a panel in it has the focus.
STATES.update({dialog: {"showing"}, panel: {"focusable", "focused", "showing"}})
result["overview open"] = found()
# The session has just started: no window is active, and the stage says it has the focus.
STATES.update({stage: {"focusable", "focused", "showing"}, panel: {"focusable"}})
result["session start"] = found()
# Nothing of the shell has the focus either.
STATES.update({stage: {"focusable", "showing"}})
result["nothing"] = found()
""",
	)
	assert value == {
		"dialog in front": ["dialog", "entry"],
		"overview open": ["stage", "panel"],
		"session start": ["stage", "stage"],
		"nothing": [None, None],
	}
