"""Desktop Icons NG, the GNOME Shell extension that draws Ubuntu's desktop icons in a GTK 3 window of
its own program, ding.js.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_desktopIcons.py

Each icon is a focusable box the extension names, three boxes below the monitor's grid, and says nothing
of the set it is in. It is read as a list item with its place among the grid's icons, in the order the
extension lays them out: by column from left to right, and down each column. A container the user
cannot reach, with no named focusable box at the bottom, is not counted.
"""

from pathlib import Path

import harness

CODE = """
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi.client import ROOT_PATH, Node
	from appModules import ding

	BUS = ":1.90"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	children = {}
	names = {}
	states = {}
	extents = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def children(self, n, limit=100):
			return list(children.get(n.key, ()))[:limit]

		def childAt(self, n, index):
			kids = children.get(n.key, ())
			return kids[index] if index < len(kids) else None

		def name(self, n):
			return names.get(n.key, "")

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def extents(self, n):
			return extents.get(n.key)


	atspiClient._client = Client()


	def node(path, parent, *nodeStates, name="", at=None):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		children.setdefault(parent.key, []).append(made)
		names[made.key] = name
		states[made.key] = set(nodeStates)
		if at:
			extents[made.key] = (*at, 96, 96)
		return made


	window = node("/window", application, "showing")
	grid = node("/grid", window, "showing")


	def icon(index, name, at):
		container = node(f"/c{index}", grid, "showing")
		outer = node(f"/c{index}/o", container, "showing")
		inner = node(f"/c{index}/o/i", outer, "showing")
		node(f"/c{index}/label", container, "showing", name=name)
		return node(f"/c{index}/o/i/icon", inner, "focusable", "showing", name=name, at=at)


	# Added out of their places: the grid's children come in the order the extension made them.
	notes = icon(0, "File notes.txt", (0, 200))
	trash = icon(1, "Trash", (120, 0))
	home = icon(2, "Home", (0, 0))
	projects = icon(3, "Folder Projects", (0, 100))
	empty = node("/c4", grid, "showing")


	def position(target):
		obj = object.__new__(ding.DesktopIcon)
		obj._propertyCache = {}
		obj.node = target
		return obj._get_positionInfo()


	result = {
		"order": [names[n.key] for n in ding.iconsOf(grid)],
		"grid": ding.gridOf(home) == grid,
		"home": position(home),
		"notes": position(notes),
		"trash": position(trash),
		"stray": position(window),
	}
"""


def test_desktopIconsSayTheirPlaceInTheGrid(tmp_path: Path) -> None:
	done = harness.runChild(tmp_path, CODE, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"order": ["Home", "Folder Projects", "File notes.txt", "Trash"],
		"grid": True,
		"home": {"indexInGroup": 1, "similarItemsInGroup": 4},
		"notes": {"indexInGroup": 3, "similarItemsInGroup": 4},
		"trash": {"indexInGroup": 4, "similarItemsInGroup": 4},
		"stray": {},
	}, done.value
