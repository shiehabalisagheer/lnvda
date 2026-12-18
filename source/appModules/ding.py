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
"""

import appModuleHandler
import controlTypes
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi.client import AppHung, Node, NodeGone
from NVDAObjects.AtSpi import AtSpi

#: Levels from an icon up to the grid that holds it: the two boxes around the icon, then its container.
ICON_LEVELS = 4
#: Icons counted, at most, in one grid.
ICON_LIMIT = 300


def _iconIn(container: Node) -> Node | None:
	"""The icon in one of the grid's containers: the first child of each box down to it."""
	c = atspiClient.client
	node = container
	for _ in range(ICON_LEVELS - 1):
		node = c.childAt(node, 0)
		if node is None:
			return None
	if "focusable" not in c.states(node) or not c.name(node):
		return None
	return node


def iconsOf(grid: Node) -> list[Node]:
	"""The grid's icons, in the order the extension lays them out: by column, then down each one."""
	c = atspiClient.client
	placed = []
	for index, container in enumerate(c.children(grid, ICON_LIMIT)):
		icon = _iconIn(container)
		if icon is None:
			continue
		extents = c.extents(icon)
		x, y = (extents[0], extents[1]) if extents else (0, 0)
		placed.append((x, y, index, icon))
	placed.sort(key=lambda item: item[:3])
	return [item[3] for item in placed]


def gridOf(icon: Node) -> Node | None:
	c = atspiClient.client
	node = icon
	for _ in range(ICON_LEVELS):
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


class AppModule(appModuleHandler.AppModule):
	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		if (
			isinstance(obj, AtSpi)
			and obj.atspiRole == "filler"
			and "focusable" in obj.atspiStates
			and obj.name
		):
			clsList.insert(0, DesktopIcon)

	def event_focusEntered(self, obj, nextHandler):
		# The grid, the icons' boxes and the monitor's window: none names anything the user chose.
		pass
