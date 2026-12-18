"""Focus events from the current item of a Qt view that does not have the keyboard.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_qtItemFocus.py

Qt 5 marks the current item of every item view focused, and says so as that item changes, whatever
has the keyboard: Kate's LSP panel says its "No LSP server" cell is focused while the keyboard is in
the editor, which silenced the editor. Such an item is the focus only while its view says it has the
focus, or while the focus is already in that view, as Dolphin's views never say they have it.
"""

from pathlib import Path

import harness

HARNESS = """
	import types

	import eventHandler
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import ROOT_PATH, Node

	BUS = ":1.77"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	roles = {}
	states = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def role(self, n):
			return roles[n.key]

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def toolkit(self, n):
			return "Qt"

		def interfaces(self, n):
			return frozenset({"Accessible"})


	atspiClient._client = Client()


	def node(path, parent, role, *nodeStates):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		roles[made.key] = role
		states[made.key] = set(nodeStates)
		return made


	frame = node("/frame", application, "frame", "active", "showing")
	editor = node("/editor", frame, "text", "focused", "focusable", "editable", "showing")
	view = node("/lsp", frame, "tree", "focusable", "showing")
	cell = node("/lsp/cell", view, "table cell", "focused", "focusable", "showing")
	other = node("/lsp/cell2", view, "table cell", "focusable", "showing")


	def candidate(source):
		return handler._rawFocusCandidate(("object:state-changed:focused", source, 1, 0, None))


	def focusOn(n):
		eventHandler.lastQueuedFocusObject = types.SimpleNamespace(node=n)
"""


def test_aQtItemIsNotTheFocusWhileTheKeyboardIsElsewhere(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	focusOn(editor)
	whileInEditor = candidate(cell)

	states[view.key].add("focused")
	viewFocused = candidate(cell)
	states[view.key].discard("focused")

	focusOn(view)
	onTheView = candidate(cell)

	focusOn(other)
	onASibling = candidate(cell)

	focusOn(editor)
	editorItself = candidate(editor)

	result = {
		"whileInEditor": whileInEditor is None,
		"viewFocused": viewFocused == cell,
		"onTheView": onTheView == cell,
		"onASibling": onASibling == cell,
		"editorItself": editorItself == editor,
	}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"whileInEditor": True,
		"viewFocused": True,
		"onTheView": True,
		"onASibling": True,
		"editorItself": True,
	}, done.value
