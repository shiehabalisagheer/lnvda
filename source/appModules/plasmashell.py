"""App module for plasmashell, Plasma's desktop shell: its panel, the application launcher, its popups
and notifications.

Each launcher or popup is an unnamed top-level frame that takes the keyboard, and names nothing the
user chose; as for KWin's switcher, it is neither said as it takes the focus nor as an ancestor of
what has it, and the launcher is heard from its search field and the item that has the focus.

Plasma 5 titles the desktop's window with the name of its containment and the screen's rectangle as Qt
prints it for debugging, "Desktop @ QRect(0,0 1280x1024)"; it is said by its name alone.
"""

import re

import appModuleHandler
import controlTypes
from NVDAObjects import NVDAObject

from .kwin_wayland import UnnamedTopLevel, isUnnamedTopLevel

#: The rectangle Plasma 5 adds to the title of the desktop's window.
_SCREEN_RECTANGLE = re.compile(r"\s+@\s+QRect\([^)]*\)\s*$")


class DesktopWindow(NVDAObject):
	"""The desktop's window, named without the rectangle of its screen."""

	def _get_name(self) -> str:
		return _SCREEN_RECTANGLE.sub("", super().name or "")


class AppModule(appModuleHandler.AppModule):
	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		if isUnnamedTopLevel(obj):
			clsList.insert(0, UnnamedTopLevel)
		elif obj.role in (controlTypes.Role.FRAME, controlTypes.Role.WINDOW) and _SCREEN_RECTANGLE.search(
			obj.name or "",
		):
			clsList.insert(0, DesktopWindow)

	def event_gainFocus(self, obj, nextHandler):
		if isinstance(obj, UnnamedTopLevel):
			return
		nextHandler()
