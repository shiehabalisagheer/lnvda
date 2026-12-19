"""App module for Caja, MATE's file manager.

Caja shows a folder it opens in the view that showed the folder before, and moves no focus: the view's
items are replaced, the window is renamed after the folder, and an item may be selected. Windows
Explorer moves the focus into the new folder's list, which NVDA speaks; here the new folder's name is
spoken, and an item Caja selects in it, such as the folder just left, becomes the focus.

When the focus goes back to a folder's window after a menu, Caja focuses the icon view, not its file
under the cursor. Windows Explorer's list gives its focused item the focus, which NVDA alone says; so
here the file under the cursor becomes the focus, and the window and the view are not said again.
"""

import api
import appModuleHandler
import controlTypes
import eventHandler
import ui
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import NodeGone
from linuxPlatform.menuReturn import ReturnFromMenus
from NVDAObjects.AtSpi import AtSpi, IconItem, _client


def _isIconOfFocusedView(obj) -> bool:
	"""Whether obj is a file in an icon view that has, or last had, the focus."""
	if not isinstance(obj, IconItem):
		return False
	focus = api.getFocusObject()
	if not isinstance(focus, AtSpi):
		return False
	if focus.node == obj.atspiParentNode:
		return True
	if not isinstance(focus, IconItem):
		return False
	# The file that had the focus went with the folder it was in.
	if "defunct" in focus.atspiStates:
		return True
	# First-letter navigation (NVDAObjects.AtSpi.typeAhead) moves Caja's cursor from one file to another
	# through AT-SPI, which Caja tells of by the new file's focused state alone.
	return focus.atspiParentNode == obj.atspiParentNode and focus != obj


def _iconUnderCursor(view):
	"""The file of view, Caja's icon view, that has Caja's cursor, or None."""
	if not isinstance(view, AtSpi) or view.atspiRole != "layered pane":
		return None
	try:
		found = _client().matchesWithState(view.node, "focused", 1)
	except NodeGone:
		return None
	icon = handler.getObject(found[0]) if found and found[0] != view.node else None
	return icon if isinstance(icon, IconItem) else None


class AppModule(ReturnFromMenus, appModuleHandler.AppModule):
	def event_gainFocus(self, obj, nextHandler):
		icon = _iconUnderCursor(obj)
		if icon is not None:
			eventHandler.queueEvent("gainFocus", icon)
			return
		super().event_gainFocus(obj, nextHandler)

	def event_nameChange(self, obj, nextHandler):
		if obj == api.getForegroundObject() and obj.role == controlTypes.Role.FRAME and obj.name:
			ui.message(obj.name)
			return
		nextHandler()

	def event_stateChange(self, obj, nextHandler):
		# Caja never reports an icon selected, only focused, but sends no event for that.
		if (
			_isIconOfFocusedView(obj)
			and "focused" in obj.atspiStates
			and obj != eventHandler.lastQueuedFocusObject
		):
			eventHandler.queueEvent("gainFocus", obj)
			return
		nextHandler()
