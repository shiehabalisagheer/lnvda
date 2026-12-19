"""Saying only the control when the focus goes back to a program's window after its own menu or dialog.

GTK draws a program's menus and dialogs in windows of their own, so the focus going back after one
comes as the program's window being the foreground again, and as each container around the focus being
entered again. On Windows, where a menu is no window of its own, NVDA says only the control that has
the focus. An app module that mixes ReturnFromMenus in before appModuleHandler.AppModule does the same.

The focus coming from another program is said as usual, window and all.
"""

import time

import api
from controlTypes import Role
from NVDAObjects import NVDAObject

#: Seconds the program may be without the focus and still count as returning from its own menu or
#: dialog: closing a dialog can give the desktop the focus for a moment before the window has it.
BACK_FROM_ELSEWHERE_SECONDS = 1.0
MENU_ITEM_ROLES = frozenset({Role.MENUITEM, Role.CHECKMENUITEM, Role.RADIOMENUITEM, Role.MENU})


def _key(obj: NVDAObject | None) -> tuple[str, str] | None:
	node = getattr(obj, "node", None)
	return node.key if node is not None else None


class ReturnFromMenus:
	#: The window the focus was last in, by its key, and the keys of the focus's ancestors there.
	_frameKey: tuple[str, str] | None = None
	_frameAncestorKeys: frozenset[tuple[str, str]] = frozenset()
	#: Whether the focus has just come to the program from another one, which is said as usual.
	_justEntered = False
	#: Whether the focus is going back to the window it left for a menu or a dialog of the program's
	#: own, so that neither the window nor the ancestors it had there are said again.
	_returning = False
	#: When the focus last left the program.
	_leftAt = 0.0
	#: The control the focus was last said on, by its key, and when.
	_lastFocusKey: tuple[str, str] | None = None
	_lastFocusAt = 0.0

	def event_appModule_loseFocus(self) -> None:
		self._leftAt = time.monotonic()

	def event_appModule_gainFocus(self) -> None:
		self._justEntered = time.monotonic() - self._leftAt > BACK_FROM_ELSEWHERE_SECONDS

	def event_foreground(self, obj: NVDAObject, nextHandler) -> None:
		key = _key(obj)
		if not self._justEntered and obj.role == Role.FRAME and key is not None:
			if key == self._frameKey:
				self._returning = True
				return
			focus = api.getFocusObject()
			if focus is not None and focus.role in MENU_ITEM_ROLES:
				# The window a menu is drawn in, which GTK names after the program's.
				return
		nextHandler()

	def event_focusEntered(self, obj: NVDAObject, nextHandler) -> None:
		if self._returning and _key(obj) in self._frameAncestorKeys:
			return
		focus = api.getFocusObject()
		if obj.role == Role.FRAME and focus is not None and focus.role in MENU_ITEM_ROLES:
			# The window a menu is drawn in, which GTK names after the program's.
			return
		nextHandler()

	def event_gainFocus(self, obj: NVDAObject, nextHandler) -> None:
		self._justEntered = False
		key = _key(obj)
		if (
			obj.role == Role.ROOTPANE
			and self._frameKey is not None
			and _key(api.getForegroundObject()) == self._frameKey
		):
			# The window's root pane, named after the window, takes the focus for a moment before the
			# control gets it back, after a menu or a dialog and at times after that.
			self._returning = True
			return
		if (
			self._returning
			and key is not None
			and key == self._lastFocusKey
			and time.monotonic() - self._lastFocusAt < BACK_FROM_ELSEWHERE_SECONDS
		):
			# The same control again, after the root pane had the focus between.
			self._returning = False
			return
		self._returning = False
		if key is not None:
			self._lastFocusKey = key
			self._lastFocusAt = time.monotonic()
		nextHandler()
		foreground = api.getForegroundObject()
		frameKey = _key(foreground)
		if (
			foreground is not None
			and foreground.role == Role.FRAME
			and frameKey is not None
			and obj.role not in MENU_ITEM_ROLES
		):
			self._frameKey = frameKey
			self._frameAncestorKeys = frozenset(
				k for a in api.getFocusAncestors() if (k := _key(a)) is not None
			)
