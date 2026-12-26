"""App module for Desktop Icons NG (DING), the GNOME Shell extension that draws Ubuntu's desktop icons.
The extension runs them in a GTK 3 window of a gjs program of its own, ding.js, one window for each
monitor.

Each icon is a focusable box that the extension names, as "Home", "Trash", "Folder Projects" or
"File notes.txt", and that says nothing of the set it is in. It lies three boxes below the monitor's
grid: the icon's container, and two boxes around the icon itself. NVDA reads the icons of the Windows
desktop as the items of a list, with their place among them ("Recycle Bin 1 of 3"). So each icon is
read here as a list item, with its place among the grid's icons in the order the extension lays them
out: by column from left to right, and down each column. The boxes and the window around the icons
name nothing the user chose, the window being titled with the extension's own codes on the desktop, so
none is said as the focus enters it.

The extension has laid its icons out three ways. Up to Ubuntu 24.04 the focusable box is three boxes
below the icon's container, as above. In Ubuntu 26.04 it is the container itself, and it names the
icon with its kind after it ("Home Folder"). From Ubuntu 26.10 the extension is built on GTK 4: the
icon is an empty focusable box at the end of its container, with GTK's label role, which would be read
as a line of text. Each is read the same way, as a list item with its place.

When the last window closes, or is minimised, the monitor's window is activated with no icon focused: the
window itself is then the focus. It is read as the desktop, as NVDA says on Windows, where its title
("Desktop Icons 1") would be said, or nothing at all.
"""

import appModuleHandler
import controlTypes
import ui
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi.client import AppHung, Node, NodeGone
from NVDAObjects.AtSpi import AtSpi

#: Levels below a container that the icon may lie: GTK 3's three boxes down to it.
ICON_DEPTH = 3
#: Children of each box looked at for the icon: a container holds its picture, its label and, on
#: GTK 4, the icon.
ICON_BREADTH = 4
#: Icons counted, at most, in one grid.
ICON_LIMIT = 300


def _isIcon(node: Node) -> bool:
	c = atspiClient.client
	return "focusable" in c.states(node) and bool(c.name(node))


def _iconIn(container: Node) -> Node | None:
	"""The icon in one of the grid's containers: the container itself, or the first focusable named box
	down to ICON_DEPTH levels below it."""
	c = atspiClient.client
	level = [container]
	for _depth in range(ICON_DEPTH + 1):
		below = []
		for node in level:
			if _isIcon(node):
				return node
			below.extend(c.children(node, ICON_BREADTH))
		level = below
	return None


def iconsOf(grid: Node) -> list[Node]:
	"""The grid's icons, in the order the extension lays them out: by column, then down each one."""
	c = atspiClient.client
	placed = []
	for index, container in enumerate(c.children(grid, ICON_LIMIT)):
		icon = _iconIn(container)
		if icon is None:
			continue
		# GTK 4's icon is an empty box at the end of its container, which places the icon.
		extents = c.extents(container if icon is not container else icon) or c.extents(icon)
		x, y = (extents[0], extents[1]) if extents else (0, 0)
		placed.append((x, y, index, icon))
	placed.sort(key=lambda item: item[:3])
	return [item[3] for item in placed]


def _levelsToGrid(icon: Node) -> int:
	"""Levels from icon up to its grid, as the extension's layout has them."""
	c = atspiClient.client
	if c.role(icon) == "label":
		# GTK 4: the icon, its container, the grid.
		return 2
	first = c.childAt(icon, 0)
	if first is not None and c.role(first) == "icon":
		# GTK 3 up to Ubuntu 24.04: the two boxes around the icon, its container, the grid.
		return 4
	# GTK 3 from Ubuntu 26.04: the icon is its container.
	return 1


def gridOf(icon: Node) -> Node | None:
	c = atspiClient.client
	node = icon
	for _ in range(_levelsToGrid(icon)):
		node = c.parent(node)
		if node is None:
			return None
	return node


class DesktopIcon(AtSpi):
	"""An icon on the desktop, read as an item of the list the desktop's icons make."""

	role = controlTypes.Role.LISTITEM

	def _get_positionInfo(self) -> dict[str, int]:
		try:
			grid = gridOf(self.node)
			if grid is None:
				return {}
			icons = iconsOf(grid)
		except (AppHung, NodeGone):
			return {}
		if self.node not in icons:
			return {}
		return {"indexInGroup": icons.index(self.node) + 1, "similarItemsInGroup": len(icons)}


class DesktopWindow(AtSpi):
	"""A monitor's window of icons, which is the focus when no icon is."""

	def _get_name(self) -> str:
		# Translators: The name of the window of the desktop's icons, which has the focus when no window
		# of a program does and no icon is focused, as when the last window closes.
		return _("Desktop")


class AppModule(appModuleHandler.AppModule):
	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		if isinstance(obj, AtSpi) and obj.atspiRole == "frame" and obj.atspiParentRole == "application":
			clsList.insert(0, DesktopWindow)
			return
		if (
			isinstance(obj, AtSpi)
			and obj.atspiRole in ("filler", "label")
			and "focusable" in obj.atspiStates
			and obj.name
		):
			clsList.insert(0, DesktopIcon)

	def event_focusEntered(self, obj, nextHandler):
		# The grid, the icons' boxes and the monitor's window: none names anything the user chose.
		pass

	def event_gainFocus(self, obj, nextHandler):
		if isinstance(obj, DesktopWindow):
			# Said alone: its role and the boxes in it name nothing for the user.
			ui.message(obj.name)
			return
		nextHandler()
