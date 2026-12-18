"""App module for Dolphin, KDE's file manager.

Dolphin's status bar is a panel of its own, not one with the status bar role: the count and size of
the folder's items or of those selected, the zoom slider, the space free, and a progress bar for a
folder being read. It is found by what it holds, a label, a slider and a progress bar, which no other
panel of Dolphin's main window has together, in any language.

A folder Dolphin opens replaces the items of its view and renames the window after the folder. Its
view then says that it gains the focus, before its first item, if any, does; the folder's name is
spoken then, as in Caja, so that an empty folder says something too.
"""

import api
import appModuleHandler
import controlTypes
import ui
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import AppHung, Node, NodeGone
from NVDAObjects import NVDAObject

#: Roles whose children are not looked through for the status bar: the views' items and the menus.
_NOT_SEARCHED = frozenset(
	{"list", "list box", "table", "tree", "tree table", "menu bar", "menu", "popup menu", "page tab list"}
)
#: Accessibles looked at, at most, for the status bar.
_SEARCH_LIMIT = 400
#: Roles of the status bar's fields that say nothing of the folder: the zoom slider and the button
#: that stops a folder being read.
_SKIPPED_FIELDS = frozenset({"slider", "push button", "button", "progress bar"})
#: Roles of Dolphin's view of a folder's items.
_VIEW_ROLES = frozenset({controlTypes.Role.TABLE, controlTypes.Role.LIST, controlTypes.Role.TREEVIEW})
#: What follows the folder's name in the title of Dolphin's window.
_TITLE_SEPARATOR = " \u2014 "


def _isStatusBar(node: Node) -> bool:
	c = atspiClient.client
	roles = [c.role(child) for child in c.children(node)]
	return "label" in roles and "slider" in roles and "progress bar" in roles


def findStatusBar(window: Node) -> Node | None:
	"""Dolphin's status bar in window, looked for breadth first."""
	c = atspiClient.client
	queue = [window]
	visited = 0
	while queue and visited < _SEARCH_LIMIT:
		node = queue.pop(0)
		for child in c.children(node):
			visited += 1
			role = c.role(child)
			if role == "status bar":
				return child
			if role in ("filler", "panel") and _isStatusBar(child):
				return child
			if role not in _NOT_SEARCHED:
				queue.append(child)
	return None


def statusBarText(statusBar: Node) -> str:
	"""What the status bar says of the folder: its fields that show, but the zoom slider, the label
	naming it and the stop button."""
	c = atspiClient.client
	children = c.children(statusBar)
	roles = [c.role(child) for child in children]
	parts = []
	for index, child in enumerate(children):
		if roles[index] in _SKIPPED_FIELDS or "showing" not in c.states(child):
			continue
		if index + 1 < len(roles) and roles[index + 1] == "slider":
			# The slider's own label.
			continue
		if text := c.name(child).strip():
			parts.append(text)
	return "  ".join(parts)


def folderName(title: str) -> str:
	"""The folder's name in the title of Dolphin's window, without the application's."""
	return title.rsplit(_TITLE_SEPARATOR, 1)[0]


class AppModule(appModuleHandler.AppModule):
	def _get_statusBar(self) -> NVDAObject | None:
		found = super()._get_statusBar()
		if found is not None:
			return found
		foreground = api.getForegroundObject()
		node = getattr(foreground, "node", None)
		if node is None:
			return None
		try:
			statusBar = findStatusBar(node)
		except (AppHung, NodeGone):
			return None
		return handler.getObject(statusBar) if statusBar is not None else None

	def getStatusBarText(self, obj: NVDAObject) -> str:
		node = getattr(obj, "node", None)
		if node is None:
			raise NotImplementedError
		try:
			return statusBarText(node)
		except (AppHung, NodeGone):
			return ""

	def event_gainFocus(self, obj: NVDAObject, nextHandler) -> None:
		# Dolphin's view takes the focus as it shows a folder, before the folder's first item if it has
		# one, and is the focus in an empty folder. It has no name, so the folder's is said in place of
		# the view's role.
		if obj.role in _VIEW_ROLES and "focusable" not in getattr(obj, "atspiStates", ("focusable",)):
			ui.message(folderName(api.getForegroundObject().name or ""))
			return
		nextHandler()
