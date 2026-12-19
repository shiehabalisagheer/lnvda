# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2006-2026 NV Access Limited, Bill Dengler, Leonard de Ruijter, Cyrille Bougot
# This file may be used under the terms of the GNU General Public License, version 2 or later, as modified by the NVDA license.
# For full terms and any additional permissions, see the NVDA license file: https://github.com/nvaccess/nvda/blob/master/copying.txt

"""App module for LibreOffice (``soffice.bin``) over AT-SPI on Linux."""

import time

import api
import appModuleHandler
import braille
import config
import core
import eventHandler
import speech
import textInfos
from config.configFlags import OutputMode
from controlTypes import OutputReason, Role, State, TextPosition
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import Node, NodeGone
from NVDAObjects import NVDAObject
from NVDAObjects.AtSpi import AtSpi, _client
from NVDAObjects.behaviors import EditableTextBase
from scriptHandler import isScriptWaiting, script
from speech import sayAll

#: Seconds within which the focus coming back to LibreOffice is taken for the same visit, not a new one.
BACK_FROM_ELSEWHERE_SECONDS = 1.0
#: Roles of the items of LibreOffice's menus, which GTK draws in windows of their own.
_MENU_ITEM_ROLES = frozenset({Role.MENUITEM, Role.CHECKMENUITEM, Role.RADIOMENUITEM, Role.MENU})
#: How long ``script_changeTextFormatting`` waits for LibreOffice to update attributes after a shortcut.
_FORMAT_POLL_TIMEOUT = 0.15
_FORMAT_POLL_INTERVAL = 0.02
#: Children visited at most when reading text inside an Impress slide shape.
_SHAPE_CHILD_LIMIT = 32
#: AT-SPI roles treated as static text runs when walking children of a slide shape.
_SHAPE_TEXT_ROLES = frozenset({"paragraph", "heading", "list item", "static", "label"})

#: Mapping from formatting shortcut main key (lower-cased) to the FormatField key it changes.
_SHORTCUT_FORMAT_ATTR: dict[str, str] = {
	"b": "bold",
	"i": "italic",
	"u": "underline",
	"d": "underline",
	"p": "text-position",
	"l": "text-align",
	"e": "text-align",
	"r": "text-align",
	"j": "text-align",
	"[": "font-size",
	"]": "font-size",
}


def _formattingConfig() -> dict[str, object]:
	"""Document formatting configuration with every attribute enabled for change announcements."""
	fmt = config.conf["documentFormatting"].copy()
	fmt["fontAttributeReporting"] = OutputMode.SPEECH
	fmt["reportFontName"] = True
	fmt["reportFontSize"] = True
	fmt["reportStyle"] = True
	fmt["reportColor"] = True
	fmt["reportSuperscriptsAndSubscripts"] = True
	fmt["reportAlignment"] = True
	fmt["reportHeadings"] = True
	return fmt


def _flattenSpeech(sequence) -> list[object]:
	out: list[object] = []
	for item in sequence:
		if isinstance(item, list):
			out.extend(item)
		else:
			out.append(item)
	return out


def _childParagraphText(root: Node, limit: int = _SHAPE_CHILD_LIMIT) -> str | None:
	"""Text inside an Impress slide shape or text box collected from its descendant paragraphs."""
	c = _client()
	lines: list[str] = []
	try:
		stack: list[tuple[Node, int]] = [(child, 1) for child in reversed(c.children(root)[:limit])]
	except NodeGone:
		return None
	visited = 0
	while stack and visited < limit:
		node, depth = stack.pop()
		visited += 1
		try:
			ifaces = c.interfaces(node)
			text = c.text(node).strip() if "Text" in ifaces else ""
			if text:
				lines.append(text)
				continue
			name = c.name(node).strip()
			if name and c.role(node) in _SHAPE_TEXT_ROLES:
				lines.append(name)
			elif depth < 2:
				for child in reversed(c.children(node)[:limit]):
					stack.append((child, depth + 1))
		except NodeGone:
			continue
	return "\n".join(lines) if lines else None


class LibreOfficeText(NVDAObject):
	"""Editable text in LibreOffice with formatting shortcut announcements (issue #148)."""

	def _snapshotCaretFormat(
		self,
		formatConfig: dict[str, object] | None = None,
	) -> tuple[textInfos.FormatField, Role, int | None]:
		cfg = formatConfig if formatConfig is not None else _formattingConfig()
		field = textInfos.FormatField()
		try:
			info = self.makeTextInfo(textInfos.POSITION_CARET)
		except (RuntimeError, NotImplementedError, LookupError):
			try:
				info = self.makeTextInfo(textInfos.POSITION_FIRST)
			except (RuntimeError, NotImplementedError, LookupError):
				info = None
		if info is not None:
			try:
				info.expand(textInfos.UNIT_CHARACTER)
				for item in info.getTextWithFields(cfg):
					if isinstance(item, textInfos.FieldCommand) and item.command == "formatChange":
						if isinstance(item.field, textInfos.FormatField):
							field = textInfos.FormatField(item.field)
						break
				else:
					if hasattr(info, "_getFormatFieldAndOffsets"):
						f, _ = info._getFormatFieldAndOffsets(
							info._startOffset,
							cfg,
							calculateOffsets=False,
						)
						field = textInfos.FormatField(f)
			except (RuntimeError, NotImplementedError, LookupError):
				pass
		role = self.role
		level = self.positionInfo.get("level") if role == Role.HEADING else None
		return (field, role, level)

	def event_gainFocus(self) -> None:
		self._lastCaretFormat = self._snapshotCaretFormat()
		super().event_gainFocus()

	def event_caret(self) -> None:
		self._lastCaretFormat = self._snapshotCaretFormat()
		super().event_caret()

	def _fallbackCacheForShortcut(
		self,
		gesture,
		afterField: textInfos.FormatField,
		afterRole: Role,
		afterLevel: int | None,
	) -> tuple[textInfos.FormatField, Role, int | None]:
		mainKey = (getattr(gesture, "mainKeyName", "") or "").lower()
		mods = {str(m).lower() for m in getattr(gesture, "modifierNames", ())}
		if mainKey in ("1", "2", "3", "4", "5") and afterRole == Role.HEADING:
			return (afterField, Role.PARAGRAPH, None)
		if mainKey == "0" and afterRole == Role.PARAGRAPH:
			return (afterField, Role.HEADING, 1)
		if mainKey == "b" and "shift" in mods:
			attr = "text-position"
		else:
			attr = _SHORTCUT_FORMAT_ATTR.get(mainKey)
		if not attr:
			return (afterField, afterRole, afterLevel)
		cache = textInfos.FormatField(afterField)
		if attr in ("bold", "italic", "underline"):
			cache[attr] = not bool(afterField.get(attr))
		elif attr == "text-position":
			curPos = afterField.get("text-position", TextPosition.UNDEFINED)
			if curPos in (TextPosition.SUPERSCRIPT, TextPosition.SUBSCRIPT):
				cache[attr] = TextPosition.BASELINE
			else:
				cache[attr] = TextPosition.SUPERSCRIPT if mainKey == "p" else TextPosition.SUBSCRIPT
				if curPos == TextPosition.UNDEFINED:
					afterField[attr] = TextPosition.BASELINE
		elif attr in ("text-align", "font-size"):
			cache.pop(attr, None)
		return (cache, afterRole, afterLevel)

	@script(
		gestures=[
			"kb:control+b",
			"kb:control+i",
			"kb:control+u",
			"kb:control+d",
			"kb:control+shift+p",
			"kb:control+shift+b",
			"kb:control+l",
			"kb:control+e",
			"kb:control+r",
			"kb:control+j",
			"kb:control+0",
			"kb:control+1",
			"kb:control+2",
			"kb:control+3",
			"kb:control+4",
			"kb:control+5",
			"kb:control+[",
			"kb:control+]",
		],
	)
	def script_changeTextFormatting(self, gesture) -> None:
		"""Pass a formatting shortcut to LibreOffice and announce the resulting change."""
		fmtConfig = _formattingConfig()
		before = self._snapshotCaretFormat(fmtConfig)
		lastKnown = getattr(self, "_lastCaretFormat", None)
		gesture.send()
		deadline = time.monotonic() + _FORMAT_POLL_TIMEOUT
		self.invalidateCache()
		after = self._snapshotCaretFormat(fmtConfig)
		while after == before and time.monotonic() < deadline:
			time.sleep(_FORMAT_POLL_INTERVAL)
			self.invalidateCache()
			after = self._snapshotCaretFormat(fmtConfig)
		if after == before and lastKnown is not None and lastKnown != after:
			before = lastKnown
		self._lastCaretFormat = after

		beforeField, beforeRole, beforeLevel = before
		afterField, afterRole, afterLevel = after
		if before == after:
			beforeField, beforeRole, beforeLevel = self._fallbackCacheForShortcut(
				gesture,
				afterField,
				afterRole,
				afterLevel,
			)

		sequence: list[object] = []
		if (afterRole, afterLevel) != (beforeRole, beforeLevel):
			if afterRole == Role.HEADING:
				sequence.extend(
					speech.getObjectPropertiesSpeech(
						self,
						reason=OutputReason.FOCUS,
						role=True,
						positionInfo_level=True,
					),
				)
			elif afterRole == Role.PARAGRAPH:
				sequence.append(Role.PARAGRAPH.displayString)
		sequence.extend(
			speech.getFormatFieldSpeech(
				textInfos.FormatField(afterField),
				attrsCache=beforeField,
				formatConfig=fmtConfig,
			),
		)
		if sequence:
			speech.speak(sequence)


class LibreOfficeParagraph(LibreOfficeText):
	"""A paragraph, heading, or block quote in LibreOffice Writer (issue #147):

	Speaks the line at the caret on focus (plus role/level only on headings and block quotes),
	omits redundant multiline chatter, and avoids repeating the old paragraph when crossing into
	another paragraph.
	"""

	#: Say all goes on into the paragraphs after this one, which Writer links with flows-to relations.
	sayAllFollowsFlowsTo = True

	def _get_states(self) -> set[State]:
		states = super().states
		states.discard(State.MULTILINE)
		# Writer marks a paragraph selected, and every paragraph multi-selectable, while text in it is
		# selected; NVDA reports the selected text itself.
		states.discard(State.SELECTED)
		states.discard(State.MULTISELECTABLE)
		return states

	def event_stateChange(self) -> None:
		# The state Writer changes on a paragraph that has the focus is the selected state above, as the
		# selection grows into or out of it; speaking the paragraph's states then said "selected
		# editable" over the selected text.
		braille.handler.handleUpdate(self)

	def reportFocus(self) -> None:
		if sayAll.SayAllHandler.isRunning():
			# Say all moves the caret from paragraph to paragraph, and Writer reports each move as a
			# change of focus; say all is reading that paragraph already. A CompoundDocument keeps quiet
			# about such moves on Windows in the same way.
			return
		speech.getObjectPropertiesSpeech(self, reason=OutputReason.ONLYCACHE)
		sequence: list[object] = []
		if self.role == Role.HEADING:
			sequence.extend(
				speech.getObjectPropertiesSpeech(
					self,
					reason=OutputReason.FOCUS,
					role=True,
					positionInfo_level=True,
				),
			)
		elif self.role == Role.BLOCKQUOTE:
			sequence.extend(
				speech.getObjectPropertiesSpeech(
					self,
					reason=OutputReason.FOCUS,
					role=True,
				),
			)
		try:
			info = self.makeTextInfo(textInfos.POSITION_SELECTION)
		except (NotImplementedError, RuntimeError):
			try:
				info = self.makeTextInfo(textInfos.POSITION_FIRST)
			except (NotImplementedError, RuntimeError):
				info = None
		if info is not None:
			if not info.isCollapsed:
				sequence.extend(speech.getPreselectedTextSpeech(info.text))
			else:
				info.expand(textInfos.UNIT_LINE)
				sequence.extend(
					_flattenSpeech(
						speech.getTextInfoSpeech(
							info,
							unit=textInfos.UNIT_LINE,
							reason=OutputReason.CARET,
						),
					),
				)
		if sequence:
			speech.speak(sequence)

	def _hasCaretMoved(self, bookmark, retryInterval=0.01, timeout=None, origWord=None):
		if handler.isBlurred(self.node) or eventHandler.isPendingEvents("gainFocus"):
			return (False, None)
		try:
			self.makeTextInfo(textInfos.POSITION_CARET)
		except RuntimeError:
			return (False, None)
		return super()._hasCaretMoved(
			bookmark,
			retryInterval=retryInterval,
			timeout=timeout,
			origWord=origWord,
		)

	def _caretMovementScriptHelper(self, gesture, unit) -> None:
		try:
			info = self.makeTextInfo(textInfos.POSITION_CARET)
		except Exception:  # noqa: BLE001
			gesture.send()
			return
		bookmark = info.bookmark
		gesture.send()
		caretMoved, newInfo = self._hasCaretMoved(bookmark)
		if newInfo is None or handler.isBlurred(self.node) or eventHandler.isPendingEvents("gainFocus"):
			return
		if not caretMoved and self.shouldFireCaretMovementFailedEvents:
			eventHandler.executeEvent("caretMovementFailed", self, gesture=gesture)
		self._caretScriptPostMovedHelper(unit, gesture, newInfo)


#: How long Calc is given to change its selection after Shift with an arrow before it is read.
CALC_SELECTION_DELAY_MS = 100


class CalcCellOverlay(EditableTextBase, LibreOfficeText):
	"""In-place editing overlay for LibreOffice Calc spreadsheet cells (issue #149):

	Passes navigation keys straight through while moving across cells, and enables character/word
	caret reading and formatting announcements once inline editing is active.
	"""

	def script_caret_newLine(self, gesture) -> None:
		gesture.send()

	def script_changeTextFormatting(self, gesture) -> None:
		if not self._isEditing:
			gesture.send()
			return
		super().script_changeTextFormatting(gesture)

	def _caretMovementScriptHelper(self, gesture, unit) -> None:
		if not self._isEditing:
			gesture.send()
			return
		super()._caretMovementScriptHelper(gesture, unit)

	@script(
		gestures=(
			"kb:shift+upArrow",
			"kb:shift+downArrow",
			"kb:shift+leftArrow",
			"kb:shift+rightArrow",
			"kb:shift+pageUp",
			"kb:shift+pageDown",
			"kb:shift+control+leftArrow",
			"kb:shift+control+rightArrow",
			"kb:shift+control+upArrow",
			"kb:shift+control+downArrow",
			"kb:shift+home",
			"kb:shift+end",
			"kb:shift+control+home",
			"kb:shift+control+end",
		),
		canPropagate=False,
	)
	def script_caret_changeSelection(self, gesture) -> None:
		if self._isEditing:
			super().script_caret_changeSelection(gesture)
			return
		# Shift with the arrows selects cells, which Calc reports with no event NVDA speaks.
		gesture.send()
		core.callLater(CALC_SELECTION_DELAY_MS, self._reportCellSelection)

	def _reportCellSelection(self) -> None:
		if isScriptWaiting():
			# The next key reports the selection it makes.
			return
		sheet = self.parent
		node = getattr(sheet, "node", None)
		if node is None or sheet.role != Role.TABLE:
			return
		c = _client()
		try:
			count = c.selectedCount(node)
			if count < 1:
				return
			first = c.name(c.selectedChild(node, 0))
			last = c.name(c.selectedChild(node, count - 1)) if count > 1 else first
		except (NodeGone, TypeError):
			return
		if not first:
			return
		if count == 1 or first == last:
			speech.speakMessage(first)
			return
		# Translators: Reported as Shift with the arrow keys selects cells in LibreOffice Calc, with the
		# first and the last cell of the selection, such as "A1 through B3 selected".
		speech.speakMessage(_("{start} through {end} selected").format(start=first, end=last))

	def _caretMoveBySentenceHelper(self, gesture, direction: int) -> None:
		if not self._isEditing:
			gesture.send()
			return
		super()._caretMoveBySentenceHelper(gesture, direction)

	def _backspaceScriptHelper(self, unit, gesture) -> None:
		if not self._isEditing:
			gesture.send()
			return
		super()._backspaceScriptHelper(unit, gesture)

	def _deleteScriptHelper(self, unit, gesture) -> None:
		if not self._isEditing:
			gesture.send()
			return
		super()._deleteScriptHelper(unit, gesture)


class CalcCellEditPanel(NVDAObject):
	"""The panel named for the cell, "Cell A1", that holds the paragraph Calc edits a cell's text in,
	from F2 or the first key typed into the cell. It is said as the edit starts as GTK gives it, its
	role, its multi-line state and Calc's help text for the input line, over the key typed."""

	isPresentableFocusAncestor = False


class CalcSheet(NVDAObject):
	"""A sheet of a Calc document, a table that manages its cells."""

	def event_focusEntered(self) -> None:
		# The paragraph a cell is edited in lies beside the sheet, not in it, so Enter, Tab or Escape
		# from the edit enters the sheet again and said "Sheet Sheet1 table editable" before the cell.
		if self.appModule._focusWasInCellEdit:
			return
		super().event_focusEntered()


class ImpressShape(NVDAObject):
	"""A shape, drawing frame, or text box on an Impress slide (issue #150)."""

	def _get_role(self) -> Role:
		raw = self.atspiRole
		if raw in ("shape", "drawing frame"):
			return Role.SHAPE
		if raw == "text frame":
			return Role.TEXTFRAME
		return super().role

	def _get_states(self) -> set[State]:
		states = super().states
		states.discard(State.EDITABLE)
		states.discard(State.MULTILINE)
		return states

	def _get__hasNavigableText(self) -> bool:
		return False

	def _get_value(self) -> str | None:
		childText = _childParagraphText(self.node)
		if childText:
			return childText
		return super().value


def _statusBarItemText(item: NVDAObject) -> str:
	"""What one status bar field shows. Under GTK each field is a label with no name, its words
	held in its text: the page count, the word count, the page style, the language, the zoom."""
	if text := item.name or item.value:
		return text.strip() if isinstance(text, str) else str(text)
	try:
		text = item.makeTextInfo(textInfos.POSITION_ALL).text
	except (NotImplementedError, RuntimeError, LookupError, NodeGone):
		return ""
	return text.replace("\ufffc", "").strip()


class AppModule(appModuleHandler.AppModule):
	def chooseNVDAObjectOverlayClasses(self, obj, clsList) -> None:
		if not isinstance(obj, AtSpi):
			return
		if obj._isSpreadsheetCell:
			clsList.insert(0, CalcCellOverlay)
		elif obj.atspiParentRole == "document spreadsheet" and obj.atspiRole == "panel":
			clsList.insert(0, CalcCellEditPanel)
		elif obj.atspiParentRole == "document spreadsheet" and obj.role == Role.TABLE:
			clsList.insert(0, CalcSheet)
		elif obj.atspiRole in ("shape", "drawing frame", "text frame") or (
			obj.atspiParentRole == "document presentation"
			and obj.role not in (Role.PARAGRAPH, Role.HEADING, Role.EDITABLETEXT, Role.TABLE, Role.TABLECELL)
		):
			clsList.insert(0, ImpressShape)
		elif "Text" in obj.atspiInterfaces and (
			"editable" in obj.atspiStates or obj.role == Role.EDITABLETEXT
		):
			if obj.role in (Role.PARAGRAPH, Role.HEADING, Role.BLOCKQUOTE):
				clsList.insert(0, LibreOfficeParagraph)
			else:
				clsList.insert(0, LibreOfficeText)

	#: Whether the focus was last in the paragraph a Calc cell is edited in, which the sheet's own
	#: focusEntered event, before the next focus, reads.
	_focusWasInCellEdit = False

	#: The document window the focus was last in, by its key, and the keys of the focus's ancestors there.
	_frameKey: tuple[str, str] | None = None
	_frameAncestorKeys: frozenset[tuple[str, str]] = frozenset()
	#: Whether the focus has just come to LibreOffice from another program, which is said as usual.
	_justEntered = False
	#: Whether the focus is going back to the document window it left for a menu or a dialog of
	#: LibreOffice's own, so that neither the window nor the ancestors it had there are said again.
	_returning = False

	#: When the focus last left LibreOffice.
	_leftAt = 0.0
	#: The control the focus was last said on, by its key, and when.
	_lastFocusKey: tuple[str, str] | None = None
	_lastFocusAt = 0.0

	def event_appModule_loseFocus(self) -> None:
		self._leftAt = time.monotonic()

	def event_appModule_gainFocus(self) -> None:
		# A dialog closing can give the desktop the focus for a moment before the document has it.
		self._justEntered = time.monotonic() - self._leftAt > BACK_FROM_ELSEWHERE_SECONDS

	def event_foreground(self, obj: NVDAObject, nextHandler) -> None:
		# GTK draws LibreOffice's menus and dialogs in windows of their own, so the focus going back to the
		# document after one comes as the document window being the foreground again. NVDA on Windows,
		# where they are not windows of their own, says only the control that has the focus.
		node = getattr(obj, "node", None)
		if not self._justEntered and obj.role == Role.FRAME and node is not None:
			if node.key == self._frameKey:
				self._returning = True
				return
			focus = api.getFocusObject()
			if focus is not None and focus.role in _MENU_ITEM_ROLES:
				# The window a menu is drawn in, titled after the document's.
				return
		nextHandler()

	def event_focusEntered(self, obj: NVDAObject, nextHandler) -> None:
		node = getattr(obj, "node", None)
		if self._returning and node is not None and node.key in self._frameAncestorKeys:
			return
		focus = api.getFocusObject()
		if obj.role == Role.FRAME and focus is not None and focus.role in _MENU_ITEM_ROLES:
			# The window a menu is drawn in, titled after the document's.
			return
		nextHandler()

	def event_gainFocus(self, obj: NVDAObject, nextHandler) -> None:
		self._focusWasInCellEdit = isinstance(obj.parent, CalcCellEditPanel)
		self._justEntered = False
		node = getattr(obj, "node", None)
		if obj.role == Role.ROOTPANE and api.getForegroundObject() is not None:
			foregroundNode = getattr(api.getForegroundObject(), "node", None)
			if foregroundNode is not None and foregroundNode.key == self._frameKey:
				# The document window's root pane, named after the window, takes the focus for a moment
				# before the document gets it back, after a menu or a dialog and at times after that.
				self._returning = True
				return
		if (
			self._returning
			and node is not None
			and node.key == self._lastFocusKey
			and time.monotonic() - self._lastFocusAt < BACK_FROM_ELSEWHERE_SECONDS
		):
			# The same control again, after the root pane had the focus between.
			self._returning = False
			return
		self._returning = False
		if node is not None:
			self._lastFocusKey = node.key
			self._lastFocusAt = time.monotonic()
		nextHandler()
		foreground = api.getForegroundObject()
		node = getattr(foreground, "node", None)
		if (
			foreground is not None
			and foreground.role == Role.FRAME
			and node is not None
			and obj.role not in _MENU_ITEM_ROLES
		):
			self._frameKey = node.key
			self._frameAncestorKeys = frozenset(
				a.node.key for a in api.getFocusAncestors() if getattr(a, "node", None) is not None
			)

	def searchStatusBar(self, obj: NVDAObject, max_depth: int = 5) -> NVDAObject | None:
		"""Searches for and returns the status bar object among *obj*'s descendants."""
		if obj.role == Role.STATUSBAR:
			return obj
		if max_depth < 1 or obj.role not in {
			Role.DIALOG,
			Role.FRAME,
			Role.OPTIONPANE,
			Role.ROOTPANE,
			Role.WINDOW,
		}:
			return None
		for child in obj.children:
			if (statusBar := self.searchStatusBar(child, max_depth - 1)) is not None:
				return statusBar
		return None

	def _get_statusBar(self) -> NVDAObject | None:
		# Under GTK the status bar sits inside panels, which the walk above does not enter.
		return self.searchStatusBar(api.getForegroundObject()) or super()._get_statusBar()

	def getStatusBarText(self, obj: NVDAObject) -> str:
		parts = [text for child in obj.children if (text := _statusBarItemText(child))]
		return " ".join(parts)
