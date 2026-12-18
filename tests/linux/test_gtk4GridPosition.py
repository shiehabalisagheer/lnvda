"""GTK 4's grid view, which Nautilus 46 shows a folder in: a table without the Table interface whose
items are cells that give no position.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_gtk4GridPosition.py

An item says its place among the view's items while all of them fit in the scrolled window around the
view, which then shows no scroll bar. With a scroll bar showing, the view holds only the items near what
it shows, so none says a place it could not count.
"""

from pathlib import Path

import harness

CODE = """
	import NVDAHelper  # noqa: F401
	import api  # noqa: F401
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi.client import ROOT_PATH, Node
	from NVDAObjects import AtSpi as atspiObjects

	BUS = ":1.91"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	children = {}
	roles = {}
	names = {}
	states = {}
	interfaces = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def children(self, n, limit=100):
			return list(children.get(n.key, ()))[:limit]

		def childCount(self, n):
			return len(children.get(n.key, ()))

		def role(self, n):
			return roles[n.key]

		def name(self, n):
			return names.get(n.key, "")

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def attributes(self, n):
			return {"toolkit": "GTK"}

		def interfaces(self, n):
			return frozenset(interfaces.get(n.key, {"Accessible", "Component"}))

		def relations(self, n):
			return []

		def toolkit(self, n):
			return "GTK"

		def isHung(self, busName):
			return False


	atspiClient._client = Client()
	atspiObjects._client = lambda: atspiClient._client


	def node(path, parent, role, *nodeStates, name=""):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		children.setdefault(parent.key, []).append(made)
		roles[made.key] = role
		names[made.key] = name
		states[made.key] = set(nodeStates)
		return made


	scroller = node("/scroller", application, "scroll pane", "showing")
	grid = node("/grid", scroller, "table", "showing", "focusable")
	interfaces[grid.key] = {"Accessible", "Component", "Selection"}
	cells = [node(f"/grid/{i}", grid, "table cell", "showing", "focusable", name=n) for i, n in enumerate(("Docs", "alpha.txt", "beta.txt"))]
	bar = node("/scroller/bar", scroller, "scroll bar")


	def position(target):
		obj = object.__new__(atspiObjects.AtSpi)
		obj._propertyCache = {}
		obj.node = target
		return obj.positionInfo


	fits = position(cells[1])
	states[bar.key] = {"showing"}
	scrolls = position(cells[1])
	states[bar.key] = set()
	interfaces[grid.key] = {"Accessible", "Component", "Selection", "Table"}
	table = position(cells[1])
	result = {"fits": fits, "scrolls": scrolls, "table": table}
"""


def test_aGtk4GridItemSaysItsPlaceWhileEveryItemFits(tmp_path: Path) -> None:
	done = harness.runChild(tmp_path, CODE, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"fits": {"indexInGroup": 2, "similarItemsInGroup": 3},
		"scrolls": {},
		"table": {},
	}, done.value
