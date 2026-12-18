"""Dolphin, KDE's file manager: its view of a folder, its location bar and its status bar.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_dolphin.py

Dolphin's view is never marked focusable or focused, though it says that it gains the focus, which is
all an empty folder gives. Qt names an item of a view by its row and column, so the first file of a
folder just opened is the accessible the folder was. The location bar is a combo box whose field takes
the typing. The status bar is a panel holding a label, a zoom slider and a progress bar.
"""

from pathlib import Path

import harness

HARNESS = """
	import types

	import eventHandler
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import ROOT_PATH, Node

	BUS = ":1.78"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	children = {}
	roles = {}
	names = {}
	states = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def children(self, n):
			return list(children.get(n.key, ()))

		def role(self, n):
			return roles[n.key]

		def name(self, n):
			return names.get(n.key, "")

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def toolkit(self, n):
			return "Qt"

		def interfaces(self, n):
			return frozenset({"Accessible"})


	atspiClient._client = Client()


	def node(path, parent, role, *nodeStates, name=""):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		children.setdefault(parent.key, []).append(made)
		roles[made.key] = role
		names[made.key] = name
		states[made.key] = set(nodeStates)
		return made


	frame = node("/frame", application, "frame", "active", "showing", name="Documents \\u2014 Dolphin")
	view = node("/view", frame, "table", "showing", "manages-descendants")
	cell = node("/view/0", view, "table cell", "focused", "focusable", "showing", name="inner.txt")
	standard = node("/other", frame, "table", "focusable", "showing")
	combo = node("/combo", frame, "combo box", "focusable", "showing")
	field = node("/combo/field", combo, "text", "focused", "focusable", "editable", "showing")
	panel = node("/panel", frame, "filler", "showing")
	count = node("/panel/count", panel, "label", "showing", name="3 Folders")
	zoomLabel = node("/panel/zoomLabel", panel, "label", "showing", name="Zoom:")
	zoom = node("/panel/zoom", panel, "slider", "showing", name="Zoom")
	free = node("/panel/free", panel, "filler", "showing", name="7.8 GiB free")
	stop = node("/panel/stop", panel, "push button", "showing", name="Stop")
	hidden = node("/panel/hidden", panel, "label", name="Loading")
	progress = node("/panel/progress", panel, "progress bar", "showing")


	def candidate(source, gained=1):
		return handler._rawFocusCandidate(("object:state-changed:focused", source, gained, 0, None))
"""


def test_dolphinsViewIsTheFocusOfAnEmptyFolder(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	gained = candidate(view)
	lost = candidate(view, gained=0)
	standardUnfocused = candidate(standard)
	result = {
		"gained": gained == view,
		"lost": lost is None,
		"standardUnfocused": standardUnfocused is None,
	}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {"gained": True, "lost": True, "standardUnfocused": True}, done.value


def test_theFirstFileOfAFolderJustOpenedIsANewFocus(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	handler._noteQueuedQtItem(cell)
	sameName = handler._isAnotherQtItem(cell)
	names[cell.key] = "Empty"
	renamed = handler._isAnotherQtItem(cell)
	handler._noteQueuedQtItem(view)
	notAnItem = handler._isAnotherQtItem(view)
	result = {"sameName": sameName, "renamed": renamed, "notAnItem": notAnItem}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {"sameName": False, "renamed": True, "notAnItem": False}, done.value


def test_theLocationBarsFieldTakesTheFocus(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	typing = handler._qtComboEdit(combo)
	states[field.key].discard("focused")
	notTyping = handler._qtComboEdit(combo)
	notACombo = handler._qtComboEdit(view)
	result = {"typing": typing == field, "notTyping": notTyping is None, "notACombo": notACombo is None}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {"typing": True, "notTyping": True, "notACombo": True}, done.value


def test_theStatusBarIsFoundAndRead(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	from appModules import dolphin

	found = dolphin.findStatusBar(frame)
	result = {
		"found": found == panel,
		"text": dolphin.statusBarText(panel),
		"folder": dolphin.folderName(names[frame.key]),
		"untitled": dolphin.folderName("Dolphin"),
	}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"found": True,
		"text": "3 Folders  7.8 GiB free",
		"folder": "Documents",
		"untitled": "Dolphin",
	}, done.value
