"""Plasma's application launcher and desktop, read in an X session as in a Wayland one.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_plasmaLauncher.py

As the launcher opens, a search of its window for what has the focus finds the box of its grid of
favorites, marked focused, but not the item chosen in that grid, which is marked focused too: the
item is taken from the box. The desktop's window is titled with its screen's rectangle as Qt prints it
for debugging, and is said by its name alone. The grid's box, which Kirigami describes as "Grid with
4 rows, 4 columns", is not said as an ancestor, nor is any other unnamed box of the shell's.
"""

from pathlib import Path

import harness

CODE = """
	import NVDAHelper  # noqa: F401
	import api  # noqa: F401
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import ROOT_PATH, Node
	from appModules import plasmashell

	BUS = ":1.92"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	children = {}
	roles = {}
	states = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def children(self, n, limit=100):
			return list(children.get(n.key, ()))[:limit]

		def role(self, n):
			return roles[n.key]

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def toolkit(self, n):
			return "Qt"

		def matchesWithState(self, n, state, count, limit=1000):
			# Qt's search of the window lists the grid's box but leaves out the item in it.
			return [box]

		def interfaces(self, n):
			return frozenset({"Accessible"})


	atspiClient._client = Client()
	handler.activeDescendant = lambda n: None


	def node(path, parent, role, *nodeStates):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		children.setdefault(parent.key, []).append(made)
		roles[made.key] = role
		states[made.key] = set(nodeStates)
		return made


	popup = node("/popup", application, "frame", "active", "showing")
	box = node("/popup/grid", popup, "filler", "focused", "showing")
	label = node("/popup/grid/label", box, "label", "focusable", "showing")
	kate = node("/popup/grid/0", box, "list item", "focused", "showing")
	dolphin = node("/popup/grid/1", box, "list item", "showing")
	fromBox = handler._searchFocusIn(popup)
	states[kate.key] = {"showing"}
	nothingChosen = handler._searchFocusIn(popup)
	import types

	import controlTypes

	chosen = []
	plasmashell.AppModule.__new__(plasmashell.AppModule).chooseNVDAObjectOverlayClasses(
		types.SimpleNamespace(role=controlTypes.Role.PANEL, name="", atspiParentRole="frame"), chosen
	)
	result = {
		"unnamedBox": chosen == [plasmashell.UnnamedBox] and not plasmashell.UnnamedBox.isPresentableFocusAncestor,
		"fromBox": fromBox == kate,
		"nothingChosen": nothingChosen == box,
		"desktop": plasmashell._SCREEN_RECTANGLE.sub("", "Desktop @ QRect(0,0 1280x1024)"),
		"plain": plasmashell._SCREEN_RECTANGLE.sub("", "Desktop"),
	}
"""


def test_theLauncherIsHeardFromItsChosenItemAndTheDesktopByItsName(tmp_path: Path) -> None:
	done = harness.runChild(tmp_path, CODE, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"unnamedBox": True,
		"fromBox": True,
		"nothingChosen": True,
		"desktop": "Desktop",
		"plain": "Desktop",
	}, done.value
