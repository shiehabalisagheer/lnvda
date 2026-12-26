"""Desktop Icons NG, the GNOME Shell extension that draws Ubuntu's desktop icons in a GTK 3 window of
its own program, ding.js.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_desktopIcons.py

Each icon is a focusable box the extension names, three boxes below the monitor's grid, and says nothing
of the set it is in. It is read as a list item with its place among the grid's icons, in the order the
extension lays them out: by column from left to right, and down each column. A container the user
cannot reach, with no named focusable box at the bottom, is not counted.

The extension has laid its icons out three ways, and each is read the same: three boxes below the
container up to Ubuntu 24.04, the container itself in Ubuntu 26.04, and, from Ubuntu 26.10, where it is
built on GTK 4, an empty focusable box with GTK's label role at the end of the container, which was read
as a line of text. fixtures/apps/desktopIcons/ding.py lays its icons out as the GTK 4 extension does.
"""

import sys
from pathlib import Path

import harness
from desktopSession import DesktopSession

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
	roles = {}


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

		def role(self, n):
			return roles.get(n.key, "filler")


	atspiClient._client = Client()


	def node(path, parent, *nodeStates, name="", at=None, role="filler"):
		made = Node(BUS, path, None)
		roles[made.key] = role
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
		made = node(f"/c{index}/o/i/icon", inner, "focusable", "showing", name=name, at=at)
		node(f"/c{index}/o/i/icon/picture", made, "showing", role="icon")
		return made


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


	# Ubuntu 26.04: the container is the focusable box, and holds the icon's picture and its label.
	grid26 = node("/grid26", window, "showing")

	def icon26(index, name, at):
		made = node(f"/d{index}", grid26, "focusable", "showing", name=name, at=at)
		node(f"/d{index}/picture", made, "showing")
		node(f"/d{index}/label", made, "showing")
		return made

	trash26 = icon26(0, "Trash Folder", (0, 100))
	home26 = icon26(1, "Home Folder", (0, 0))

	# Ubuntu 26.10, on GTK 4: an empty focusable label at the end of the container, which places it.
	grid2610 = node("/grid2610", window, "showing")

	def icon2610(index, name, at):
		container = node(f"/e{index}", grid2610, "showing", role="panel", at=at)
		node(f"/e{index}/picture", container, "showing", role="image")
		labels = node(f"/e{index}/labels", container, "showing", role="panel")
		node(f"/e{index}/labels/text", labels, "showing", name=name.split()[0], role="label")
		return node(f"/e{index}/icon", container, "focusable", "showing", name=name, role="label")

	notes2610 = icon2610(0, "notes.txt File", (0, 200))
	home2610 = icon2610(1, "Home Folder", (0, 0))
	projects2610 = icon2610(2, "Projects Folder", (0, 100))

	result = {
		"order": [names[n.key] for n in ding.iconsOf(grid)],
		"grid": ding.gridOf(home) == grid,
		"home": position(home),
		"notes": position(notes),
		"trash": position(trash),
		"stray": position(window),
		"order26": [names[n.key] for n in ding.iconsOf(grid26)],
		"grid26": ding.gridOf(home26) == grid26,
		"home26": position(home26),
		"order2610": [names[n.key] for n in ding.iconsOf(grid2610)],
		"grid2610": ding.gridOf(home2610) == grid2610,
		"notes2610": position(notes2610),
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
		"order26": ["Home Folder", "Trash Folder"],
		"grid26": True,
		"home26": {"indexInGroup": 1, "similarItemsInGroup": 2},
		"order2610": ["Home Folder", "Projects Folder", "notes.txt File"],
		"grid2610": True,
		"notes2610": {"indexInGroup": 3, "similarItemsInGroup": 3},
	}, done.value


WINDOW_CODE = """
	import ui
	from appModules import ding

	spoken = []
	ui.message = lambda text, **kwargs: spoken.append(text)
	passedOn = []
	app = object.__new__(ding.AppModule)
	window = object.__new__(ding.DesktopWindow)
	window._propertyCache = {}
	app.event_gainFocus(window, lambda: passedOn.append("window"))
	icon = object.__new__(ding.DesktopIcon)
	icon._propertyCache = {}
	app.event_gainFocus(icon, lambda: passedOn.append("icon"))
	result = {"spoken": spoken, "passedOn": passedOn, "name": window.name}
"""


def test_theIconsWindowFocusedWithNoIconIsTheDesktop(tmp_path: Path) -> None:
	"""As the last window closes, the monitor's window of icons is activated with no icon focused: it is
	said as the desktop, where its title, the extension's own, was said or nothing at all. An icon is
	said as before."""
	done = harness.runChild(tmp_path, WINDOW_CODE, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {"spoken": ["Desktop"], "passedOn": ["icon"], "name": "Desktop"}


SESSION_CONFIG = harness.HERE / "fixtures" / "sessionConfig" / "nvda.ini"
#: Seconds from starting LNVDA to its first words; a start under the rig takes about three.
STARTUP_BOUND = 60.0


def test_gtk4DesktopIconsAreListItemsWithTheirPlace(tmp_path: Path) -> None:
	# Before, each icon of Ubuntu 26.10's desktop was said as a line of text, with no place among the
	# others: "Home Folder text".
	with DesktopSession(tmp_path / "desktop") as desktop:
		nvda = desktop.startNVDA(SESSION_CONFIG)
		nvda.waitForLog("NVDA initialized", STARTUP_BOUND)
		mark = desktop.mark()
		icons = desktop.startApp(
			[sys.executable, str(harness.HERE / "fixtures" / "apps" / "desktopIcons" / "ding.py")],
			title="DING 1",
		)
		assert icons.stdout.readline() == "ready\n"
		desktop.expect("Home Folder 1 of 4", since=mark)
		mark = desktop.mark()
		desktop.press("Down")
		desktop.expect("Projects Folder 2 of 4", since=mark)
		mark = desktop.mark()
		desktop.press("Down")
		desktop.expect("notes dot txt File 3 of 4", since=mark)
		mark = desktop.mark()
		desktop.press("Insert+Tab")
		desktop.expect("notes dot txt File list item focused 3 of 4", since=mark)
		assert not [text for text in desktop.spokenSince(0) if text.endswith(" text")], desktop.spokenSince(0)
		icons.stdin.close()
		icons.wait(10)
		desktop.close()
		assert nvda.process.returncode == 0, nvda.describe()
