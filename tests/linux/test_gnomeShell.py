"""GNOME Shell 51 app module behaviour: Alt+Tab initial selection ordering (issue 64) and Super+V
message list notifications (issue 65).

Run under the rig:
	nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeShell.py
"""

from pathlib import Path

import harness

PRELUDE = r"""
import NVDAHelper  # noqa: F401
import languageHandler

languageHandler.setLanguage("en")
import api
import controlTypes
import speech
import ui
from appModules import gnome_shell
from linuxPlatform.atspi.client import Node


class FakeObj(gnome_shell.ShellObject):
	def _get_name(self):
		return self._name

	def _get_states(self):
		return set(self._states)


class FakePanel(gnome_shell.UnnamedPanel, FakeObj):
	pass


def makeObj(cls, role, name="", states=(), parent=None, node=None):
	obj = object.__new__(cls)
	obj._propertyCache = {}
	obj.role = role
	obj._name = name
	obj._states = set(states)
	obj.parent = parent
	obj.node = node
	obj.atspiName = name
	return obj


class FakeApp(gnome_shell.AppModule):
	def __init__(self):
		pass
"""


def _run(tmp_path: Path, body: str):
	done = harness.runChild(tmp_path, PRELUDE + body, timeout=60)
	assert done.error is None, f"{done.error}\n{done.stderr[-4000:]}"
	return done.value


def test_switcherAnnouncesItsChoiceWhateverComesFirst(tmp_path: Path):
	"""GNOME 51 may mark the first Alt+Tab item SELECTED before the switcher popup gains focus: gainFocus
	on the popup announces that selection, of a named app switcher item or of an unnamed window switcher
	icon whose label was renamed just before (issue 64), even after event_foreground has cancelled
	speech, the popup already focused in AT-SPI (issue 104). A popup that gains focus with an item already
	selected and nothing said of it is scanned for the item, whether Alt is known to be held or not, as
	without linda-keyd. Calendar selections and panels holding a calendar stay silent."""
	value = _run(
		tmp_path,
		r"""
import eventHandler
import NVDAObjects.AtSpi as atspiObjects

spoken = []
ui.message = lambda text, **kw: spoken.append(text)
gnome_shell._isSwitcherModifierHeld = lambda: False
eventHandler.isPendingEvents = lambda *args, **kwargs: False
nextHandler = lambda: None

app = FakeApp()
otherFocus = makeObj(FakeObj, controlTypes.Role.EDITABLETEXT, "Search")
api.getFocusObject = lambda: otherFocus
speech.cancelSpeech = lambda: None

# 1. App switcher: item selected BEFORE switcher popup gains focus.
popup = makeObj(FakePanel, controlTypes.Role.PANEL, "", states=())
item1 = makeObj(FakeObj, controlTypes.Role.BUTTON, "Files", states={controlTypes.State.SELECTED}, parent=popup)
app.event_stateChange(item1, nextHandler)
beforeFocus = list(spoken)
popup._states.add(controlTypes.State.FOCUSED)
popup.invalidateCache()
app.event_gainFocus(popup, nextHandler)
afterFirstFocus = list(spoken)

# Subsequent Tab while popup is already focused still speaks directly on stateChange.
item2 = makeObj(
	FakeObj, controlTypes.Role.BUTTON, "Google Chrome", states={controlTypes.State.SELECTED}, parent=popup
)
app.event_stateChange(item2, nextHandler)
afterSecondTab = list(spoken)

# 2. Window switcher: unnamed icon selected + title label renamed BEFORE popup gains focus.
winPopup = makeObj(FakePanel, controlTypes.Role.PANEL, "", states=())
winIcon = makeObj(FakeObj, controlTypes.Role.BUTTON, "", states={controlTypes.State.SELECTED}, parent=winPopup)
winLabel = makeObj(FakeObj, controlTypes.Role.STATICTEXT, "Terminal — bash", states=(), parent=winPopup)
app.event_stateChange(winIcon, nextHandler)
app.event_nameChange(winLabel, nextHandler)
beforeWinFocus = list(spoken)
winPopup._states.add(controlTypes.State.FOCUSED)
winPopup.invalidateCache()
app.event_gainFocus(winPopup, nextHandler)
afterWinFocus = list(spoken)

# 3. Lock screen calendar day button selected without any popup focus stays silent.
calBox = makeObj(FakePanel, controlTypes.Role.PANEL, "", states=())
dayBtn = makeObj(FakeObj, controlTypes.Role.BUTTON, "28", states={controlTypes.State.SELECTED}, parent=calBox)
app.event_stateChange(dayBtn, nextHandler)
afterCalendar = list(spoken)

# 4. The popup ALREADY focused in AT-SPI: stateChange arrives before gainFocus, which runs
# event_foreground, cancelling speech, before event_gainFocus.
spoken.clear()
speech.cancelSpeech = lambda: spoken.clear()
app = FakeApp()
desktopFocus = makeObj(FakeObj, controlTypes.Role.PANE, "Desktop")
api.getFocusObject = lambda: desktopFocus
focusedPopup = makeObj(FakePanel, controlTypes.Role.PANEL, "", states={controlTypes.State.FOCUSED})
focusedPopup.appModule = app
item = makeObj(
	FakeObj, controlTypes.Role.BUTTON, "Terminal", states={controlTypes.State.SELECTED}, parent=focusedPopup
)
app.event_stateChange(item, nextHandler)
api.getFocusObject = lambda: focusedPopup
speech.cancelSpeech()
app.event_gainFocus(focusedPopup, nextHandler)
afterCancel = list(spoken)

# 5. Popups that gain focus with an item already selected and nothing said of it, found by a scan.
childrenMap = {}
rolesMap = {}
namesMap = {}
statesMap = {}
objectsMap = {}


def makeNode(path, role, name="", states=(), children=()):
	n = Node(":1.10", path, None)
	rolesMap[n] = role
	namesMap[n] = name
	statesMap[n] = frozenset(states)
	childrenMap[n] = list(children)
	return n


class FakeClient:
	def role(self, n):
		return rolesMap[n]

	def name(self, n):
		return namesMap[n]

	def states(self, n):
		return statesMap[n]

	def attributes(self, n):
		return {}

	def relations(self, n):
		return []

	def interfaces(self, n):
		return frozenset()

	def parent(self, n):
		return None


fakeClient = FakeClient()
gnome_shell.atspiHandler.client = lambda: fakeClient
gnome_shell.childNodes = lambda n, limit=120: childrenMap.get(n, [])
gnome_shell.atspiHandler.getObject = lambda n: objectsMap.get(n)
atspiObjects._client = lambda: fakeClient
atspiObjects.childNodes = lambda n, states=None, limit=40: childrenMap.get(n, [])


def scanned(panelNode, alt):
	spoken.clear()
	gnome_shell._isSwitcherModifierHeld = lambda: alt
	panel = makeObj(FakePanel, controlTypes.Role.PANEL, "", states={controlTypes.State.FOCUSED}, node=panelNode)
	FakeApp().event_gainFocus(panel, nextHandler)
	return list(spoken)


# 5a. An app switcher's selected item, with Alt held.
selNode = makeNode("/sw/item", "push button", "Firefox", ("selected", "showing"))
objectsMap[selNode] = makeObj(
	FakeObj, controlTypes.Role.BUTTON, "Firefox", states={controlTypes.State.SELECTED}, node=selNode
)
altHeld = scanned(makeNode("/sw", "panel", "", ("focused", "showing"), [selNode]), True)

# 5b. A window switcher's selected icon and its title label, without Alt known to be held.
iconNode = makeNode("/ws/icon", "push button", "", ("selected", "showing"))
titleNode = makeNode("/ws/label", "label", "Terminal — bash", ("showing",))
objectsMap[iconNode] = makeObj(FakeObj, controlTypes.Role.BUTTON, "", states={controlTypes.State.SELECTED}, node=iconNode)
withoutKeyd = scanned(makeNode("/ws", "panel", "", ("focused", "showing"), [iconNode, titleNode]), False)

# 5c. The date menu's panel holding a calendar, with Alt held.
calNode = makeNode("/date/cal", "calendar", "")
hdrNode = makeNode("/date/hdr", "label", "Saturday November 28")
dateMenu = scanned(makeNode("/date", "panel", "", ("focused", "showing"), [hdrNode, calNode]), True)

# 5d. A panel holding a calendar AND a selected day button, without Alt known to be held.
dayNode = makeNode("/cal/day", "push button", "1", ("selected", "showing"))
calWidget = makeNode("/cal/widget", "calendar", "", ("showing",), [dayNode])
objectsMap[dayNode] = makeObj(FakeObj, controlTypes.Role.BUTTON, "1", states={controlTypes.State.SELECTED}, node=dayNode)
calendarPanel = scanned(makeNode("/cal", "panel", "", ("focused", "showing"), [calWidget]), False)

result = {
	"backgroundEvents": sorted(gnome_shell.AppModule.backgroundEvents),
	"beforeFocus": beforeFocus,
	"afterFirstFocus": afterFirstFocus,
	"afterSecondTab": afterSecondTab,
	"beforeWinFocus": beforeWinFocus,
	"afterWinFocus": afterWinFocus,
	"afterCalendar": afterCalendar,
	"afterCancel": afterCancel,
	"altHeld": altHeld,
	"withoutKeyd": withoutKeyd,
	"dateMenu": dateMenu,
	"calendarPanel": calendarPanel,
}
""",
	)
	assert value == {
		"backgroundEvents": ["nameChange", "stateChange"],
		"beforeFocus": [],
		"afterFirstFocus": ["Files"],
		"afterSecondTab": ["Files", "Google Chrome"],
		"beforeWinFocus": ["Files", "Google Chrome"],
		"afterWinFocus": ["Files", "Google Chrome", "Terminal — bash"],
		"afterCalendar": ["Files", "Google Chrome", "Terminal — bash"],
		"afterCancel": ["Terminal"],
		"altHeld": ["Firefox"],
		"withoutKeyd": ["Terminal — bash"],
		"dateMenu": [],
		"calendarPanel": [],
	}, value


def test_switcherWindowActivateBatchQueuesGainFocusBeforeSelection(tmp_path: Path):
	"""When GNOME Shell activates Main stage, focuses the switcher popup, and selects the first
	item in the same pumpAll batch (issue #104), gainFocus is queued BEFORE stateChange/nameChange
	so event_foreground's cancelSpeech() does not silence the first Alt+Tab announcement."""
	value = _run(
		tmp_path,
		r"""
import types

import core
import eventHandler
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import ROOT_PATH

core.callLater = lambda *args, **kwargs: None
core.requestPump = lambda: None
DESKTOP = Node("org.a11y.atspi.Registry", ROOT_PATH, None)
shell = Node(":1.10", ROOT_PATH, None)
stage = Node(":1.10", "/stage", None)
popup = Node(":1.10", "/popup", None)
item = Node(":1.10", "/item", None)
label = Node(":1.10", "/label", None)

parents = {
	shell.key: DESKTOP,
	stage.key: shell,
	popup.key: stage,
	item.key: popup,
	label.key: popup,
}
roles = {
	shell.key: "application",
	stage.key: "window",
	popup.key: "panel",
	item.key: "push button",
	label.key: "label",
}
names = {
	shell.key: "gnome-shell",
	stage.key: "Main stage",
	popup.key: "",
	item.key: "Terminal",
	label.key: "Terminal — bash",
}
states = {
	stage.key: frozenset({"active", "showing"}),
	popup.key: frozenset({"focused", "showing"}),
	item.key: frozenset({"selected", "showing"}),
	label.key: frozenset({"showing"}),
}


class Client:
	def applications(self):
		return [shell]

	def desktop(self):
		return DESKTOP

	def parent(self, n):
		return parents.get(n.key)

	def role(self, n):
		return roles[n.key]

	def name(self, n):
		return names[n.key]

	def states(self, n):
		return states.get(n.key, frozenset())

	def toolkit(self, n):
		return "clutter"

	def isHung(self, busName):
		return False


atspiClient._client = Client()
handler._waylandRules = True
handler._setForeground(None)
handler._settleStartedAt = None
handler._applicationNames.clear()
handler._roles.clear()
handler._retries.clear()
handler._rescans.clear()
handler.liveRegions.handle = lambda event: False
handler._isWithheldWhileLocked = lambda node: False
handler._shouldAccept = lambda nvdaEvent, node: True
other = Node(":1.20", "/other", None)
eventHandler.lastQueuedFocusObject = types.SimpleNamespace(node=other)

queued = []
eventHandler.queueEvent = lambda name, obj: queued.append((name, obj.node.path))
handler.eventObject = lambda n: types.SimpleNamespace(
	node=n,
	role=None,
	name=names.get(n.key, ""),
	states=set(),
	value=None,
	description=None,
	keyboardShortcut=None,
	positionInfo={},
	atspiRole=roles.get(n.key, "panel"),
)

with handler._queueLock:
	handler._queue.clear()
	handler._queue.extend([
		("window:activate", stage, 0, 0, None),
		("object:state-changed:focused", popup, 1, 0, None),
		("object:state-changed:selected", item, 1, 0, None),
		("object:property-change:accessible-name", label, 0, 0, "Terminal — bash"),
	])
handler.pumpAll()
result = queued
""",
	)
	assert value == [
		["gainFocus", "/popup"],
		["stateChange", "/item"],
		["nameChange", "/label"],
	], value


def test_overviewSearchReportsTheSelectedResult(tmp_path: Path):
	"""As the user types in the overview's search entry, the shell selects the first result while the
	entry keeps the keyboard: that result is reported as a focused object, cutting off what was being
	said, and becomes the navigator object. A selected item outside the overview's controls, a result
	selected while focus is not a text field, and the deselection of the previous result stay
	silent."""
	value = _run(
		tmp_path,
		r"""
events = []
speech.cancelSpeech = lambda: events.append("cancel")
speech.speakObject = lambda obj, reason=None, **kw: events.append(("speak", obj.name, reason.name))
ui.message = lambda text, **kw: events.append(("message", text))
navigator = []
api.setNavigatorObject = lambda obj, isFocus=False: navigator.append((obj.name, isFocus)) or True
import braille


class FakeBraille:
	def message(self, text):
		events.append(("braille", text))


braille.handler = FakeBraille()

app = FakeApp()
nextHandler = lambda: None


def chain(top, roles):
	node = top
	for role in roles:
		node = makeObj(FakeObj, role, "", parent=node)
	return node


# The overview's controls hold the search entry's bin and the results view (overviewControls.js).
stage = makeObj(FakeObj, controlTypes.Role.WINDOW, "Main stage")
controls = makeObj(FakePanel, controlTypes.Role.PANEL, "", parent=stage)
entry = chain(controls, [controlTypes.Role.PANEL, controlTypes.Role.PANEL])
text = makeObj(FakeObj, controlTypes.Role.EDITABLETEXT, "", states={controlTypes.State.FOCUSED}, parent=entry)
text.appModule = app
api.getFocusObject = lambda: text
# A grid result lies nine levels below the controls: view, controller, scroll view, content, the
# provider's results, their bin, the grid, then the icon.
grid = chain(controls, [controlTypes.Role.PANEL] * 7)
first = makeObj(FakeObj, controlTypes.Role.BUTTON, "Files", states={controlTypes.State.SELECTED}, parent=grid)
app.event_stateChange(first, nextHandler)
afterFirst = list(events)

# The previous result loses its selection: nothing to say.
events.clear()
first._states.discard(controlTypes.State.SELECTED)
first.invalidateCache()
app.event_stateChange(first, nextHandler)
afterDeselect = list(events)

# A selected item elsewhere in the shell, outside the controls, while typing.
events.clear()
elsewhere = chain(stage, [controlTypes.Role.PANEL] * 3)
day = makeObj(FakeObj, controlTypes.Role.BUTTON, "28", states={controlTypes.State.SELECTED}, parent=elsewhere)
app.event_stateChange(day, nextHandler)
afterElsewhere = list(events)

# The same result selected while a password field has the focus.
events.clear()
text.role = controlTypes.Role.PASSWORDEDIT
second = makeObj(FakeObj, controlTypes.Role.BUTTON, "Settings", states={controlTypes.State.SELECTED}, parent=grid)
app.event_stateChange(second, nextHandler)
afterPassword = list(events)

result = {
	"afterFirst": afterFirst,
	"navigator": navigator,
	"afterDeselect": afterDeselect,
	"afterElsewhere": afterElsewhere,
	"afterPassword": afterPassword,
}
""",
	)
	assert value == {
		"afterFirst": ["cancel", ["speak", "Files", "FOCUS"], ["braille", "Files btn"]],
		"navigator": [["Files", True]],
		"afterDeselect": [],
		"afterElsewhere": [],
		"afterPassword": [],
	}, value


def test_overviewSearchSpeaksItsSettledStatus(tmp_path: Path):
	"""With no result, the overview shows a status label in place of the results, renamed "Searching"
	and then "No results" as each keystroke searches again: the text it settles on is spoken once the
	renaming stops, a result cancels it, and a label renamed beside a text field in a dialog, as the
	run dialog's is, is left to the rest of the module."""
	value = _run(
		tmp_path,
		r"""
import core

events = []
speech.cancelSpeech = lambda: events.append("cancel")
speech.speakObject = lambda obj, reason=None, **kw: events.append(("speak", obj.name))
ui.message = lambda text, **kw: events.append(("message", text))
api.setNavigatorObject = lambda obj, isFocus=False: True
import braille


class FakeBraille:
	def message(self, text):
		pass


braille.handler = FakeBraille()


class Timer:
	def __init__(self, delay, callback, *args):
		self.delay, self.callback, self.args, self.stopped = delay, callback, args, False

	def Stop(self):
		self.stopped = True


timers = []


def callLater(delay, callback, *args, **kwargs):
	timer = Timer(delay, callback, *args)
	timers.append(timer)
	return timer


core.callLater = callLater


def fire():
	for timer in list(timers):
		timers.remove(timer)
		if not timer.stopped:
			timer.callback(*timer.args)


app = FakeApp()
nextHandler = lambda: None


def chain(top, roles):
	node = top
	for role in roles:
		node = makeObj(FakeObj, role, "", parent=node)
	return node


stage = makeObj(FakeObj, controlTypes.Role.WINDOW, "Main stage")
controls = makeObj(FakePanel, controlTypes.Role.PANEL, "", parent=stage)
entry = chain(controls, [controlTypes.Role.PANEL, controlTypes.Role.PANEL])
text = makeObj(FakeObj, controlTypes.Role.EDITABLETEXT, "", states={controlTypes.State.FOCUSED}, parent=entry)
text.appModule = app
api.getFocusObject = lambda: text
# The results view, under the search controller, holds the status box with its label.
statusBox = chain(controls, [controlTypes.Role.PANEL] * 3)
status = makeObj(FakeObj, controlTypes.Role.LABEL, "Searching", parent=statusBox)

# A keystroke: "Searching", then "No results" before the settling time is up.
app.event_nameChange(status, nextHandler)
status._name = "No results"
app.event_nameChange(status, nextHandler)
beforeSettle = list(events)
fire()
afterSettle = list(events)

# Renamed again, then a result is selected before it settles: only the result is spoken.
events.clear()
status._name = "Searching"
app.event_nameChange(status, nextHandler)
grid = chain(controls, [controlTypes.Role.PANEL] * 7)
first = makeObj(FakeObj, controlTypes.Role.BUTTON, "Files", states={controlTypes.State.SELECTED}, parent=grid)
app.event_stateChange(first, nextHandler)
fire()
afterResult = list(events)

# A label inside a result is renamed, as its description is highlighted: not a status.
events.clear()
inResult = makeObj(FakeObj, controlTypes.Role.LABEL, "Folder", parent=first)
app.event_nameChange(inResult, nextHandler)
fire()
afterResultLabel = list(events)

# The run dialog: its text field, its content and the dialog's layout lie in a dialog.
events.clear()
dialog = makeObj(FakeObj, controlTypes.Role.DIALOG, "", parent=stage)
layout = chain(dialog, [controlTypes.Role.PANEL, controlTypes.Role.PANEL])
runText = makeObj(FakeObj, controlTypes.Role.EDITABLETEXT, "", parent=chain(layout, [controlTypes.Role.PANEL]))
runText.appModule = app
api.getFocusObject = lambda: runText
description = makeObj(FakeObj, controlTypes.Role.LABEL, "Press ESC to close", parent=layout)
app.event_nameChange(description, nextHandler)
fire()
afterDialog = list(events)

result = {
	"beforeSettle": beforeSettle,
	"afterSettle": afterSettle,
	"afterResult": afterResult,
	"afterResultLabel": afterResultLabel,
	"afterDialog": afterDialog,
}
""",
	)
	assert value == {
		"beforeSettle": [],
		"afterSettle": ["cancel", ["message", "No results"]],
		"afterResult": ["cancel", ["speak", "Files"]],
		"afterResultLabel": [],
		"afterDialog": [],
	}, value


def test_notificationActionsAnnouncedAndInvoked(tmp_path: Path):
	"""Focused Super+V notifications report their hidden action count and open an action menu on
	Applications or Shift+F10 that invokes AT-SPI doAction(0) on the chosen button (issue #65)."""
	value = _run(
		tmp_path,
		r"""
import types

from baseObject import ScriptableObject
import gui
import keyboardHandler
import wx
from linuxPlatform import menuWindow

spoken = []
ui.message = lambda text, **kw: spoken.append(text)
doActions = []

childrenMap = {}
rolesMap = {}
namesMap = {}
statesMap = {}
ifacesMap = {}


def makeNode(path, role, name="", states=(), ifaces=(), children=()):
	n = Node(":1.9", path, None)
	rolesMap[n] = role
	namesMap[n] = name
	statesMap[n] = frozenset(states)
	ifacesMap[n] = frozenset(ifaces)
	childrenMap[n] = list(children)
	return n


class FakeClient:
	def role(self, n):
		return rolesMap[n]

	def name(self, n):
		return namesMap[n]

	def states(self, n):
		return statesMap[n]

	def interfaces(self, n):
		return ifacesMap[n]

	def description(self, n):
		return ""

	def attributes(self, n):
		return {}

	def relations(self, n):
		return {}

	def parent(self, n):
		return None

	def doAction(self, n, index):
		doActions.append((n.path, index))
		return True


fakeClient = FakeClient()
gnome_shell.atspiHandler.client = lambda: fakeClient
gnome_shell.childNodes = lambda n, limit=120: childrenMap.get(n, [])
gnome_shell.atspiHandler.getObject = lambda n: None
gnome_shell._isSwitcherModifierHeld = lambda: False
import NVDAObjects.AtSpi as atspiObjects

atspiObjects._client = lambda: fakeClient
atspiObjects.childNodes = lambda n, states=None, limit=40: childrenMap.get(n, [])

app = FakeApp()
nextHandler = lambda: None

# 1. Message panel with 1 hidden action (plus unnamed close button ignored).
closeBtn = makeNode("/msg1/close", "push button", "", ("showing",), ("Action",))
openBtn = makeNode("/msg1/open", "push button", "Open fridge", (), ("Action",))
msg1Node = makeNode(
	"/msg1",
	"panel",
	"",
	("focusable", "focused", "showing"),
	children=[
		makeNode("/msg1/t", "label", "Google Chrome"),
		makeNode("/msg1/b", "label", "Download done"),
		closeBtn,
		openBtn,
	],
)
msg1Panel = makeObj(
	FakePanel, controlTypes.Role.PANEL, "", states={controlTypes.State.FOCUSABLE}, node=msg1Node
)
ScriptableObject.__init__(msg1Panel)
app.event_gainFocus(msg1Panel, nextHandler)
oneActionSpoken = spoken[-1]
oneActionDesc = msg1Panel.description

# Verify gesture bindings resolve on UnnamedPanel via ScriptableObject.
appsScript = msg1Panel.getScript(keyboardHandler.KeyboardInputGesture.fromName("applications"))
shiftF10Script = msg1Panel.getScript(keyboardHandler.KeyboardInputGesture.fromName("shift+f10"))

# 2. Message panel with 2 hidden actions (including '&' to test wx.Menu mnemonic escaping).
act1 = makeNode("/msg2/reply", "push button", "Reply & Edit", (), ("Action",))
act2 = makeNode("/msg2/dismiss", "push button", "Ignore", (), ("Action",))
msg2Node = makeNode(
	"/msg2",
	"panel",
	"",
	("focusable", "focused", "showing"),
	children=[
		makeNode("/msg2/t", "label", "Text Editor"),
		makeNode("/msg2/b", "label", "Test Body"),
		act1,
		act2,
	],
)
msg2Panel = makeObj(
	FakePanel, controlTypes.Role.PANEL, "", states={controlTypes.State.FOCUSABLE}, node=msg2Node
)
app.event_gainFocus(msg2Panel, nextHandler)
twoActionsSpoken = spoken[-1]
twoActionsDesc = msg2Panel.description

# 3. ShellNotification also exposes action count in description and binds Applications / Shift+F10.
notifNode = makeNode(
	"/notif",
	"notification",
	"",
	("focused", "showing"),
	children=[
		makeNode("/notif/t", "label", "Text Editor"),
		makeNode("/notif/b", "label", "Body"),
		act1,
		act2,
	],
)
notif = object.__new__(gnome_shell.ShellNotification)
notif._propertyCache = {}
notif.node = notifNode
ScriptableObject.__init__(notif)
notifDesc = notif.description
# Named by its text; GNOME Shell leaves out "sensitive", which is not taken for unavailable.
notifName = notif.name
notifUnavailable = controlTypes.State.UNAVAILABLE in notif.states
notifAppsScript = notif.getScript(keyboardHandler.KeyboardInputGesture.fromName("applications"))

# 4. Gesture routing and invoking an item through wx.Menu + menuWindow.
gesturesSent = []


class FakeGesture:
	def send(self):
		gesturesSent.append(True)


# Notification panel without actions speaks "No actions".
plainNode = makeNode(
	"/plain", "panel", "", ("focused",), children=[makeNode("/plain/t", "label", "Info")]
)
plainPanel = makeObj(FakePanel, controlTypes.Role.PANEL, "", node=plainNode)
plainPanel.script_activateNotificationAction(FakeGesture())
noActionsSpoken = spoken[-1]

# Non-notification container panel passes gesture through.
calNode = makeNode("/cal", "panel", "", ("focused",), children=[makeNode("/cal/w", "calendar", "")])
calPanel = makeObj(FakePanel, controlTypes.Role.PANEL, "", node=calNode)
calPanel.script_activateNotificationAction(FakeGesture())

# Run the real _showNotificationActionsMenu builder with a stubbed popup choosing item 0 ("Reply & Edit").
wxApp = wx.App(False)
popupEvents = []
gui.mainFrame = types.SimpleNamespace(
	prePopup=lambda: popupEvents.append("pre"),
	postPopup=lambda: popupEvents.append("post"),
)
origPopUp = menuWindow.popUp
seenMenuTitles = []
seenLabels = []


def fakePopUp(owner, menu, title=None):
	seenMenuTitles.append(title)
	seenLabels.extend(item.GetItemLabelText() for item in menu.GetMenuItems())
	firstItem = menu.GetMenuItems()[0]
	menuWindow._deliver(owner, firstItem)
	return True


menuWindow.popUp = fakePopUp
try:
	wx.CallAfter = lambda fn, *args, **kwargs: fn(*args, **kwargs)
	msg2Panel.script_activateNotificationAction(FakeGesture())
finally:
	menuWindow.popUp = origPopUp
	wxApp.Destroy()

result = {
	"oneActionSpoken": oneActionSpoken,
	"oneActionDesc": oneActionDesc,
	"twoActionsSpoken": twoActionsSpoken,
	"twoActionsDesc": twoActionsDesc,
	"notifDesc": notifDesc,
	"notifName": notifName,
	"notifUnavailable": notifUnavailable,
	"noActionsSpoken": noActionsSpoken,
	"gesturesSent": len(gesturesSent),
	"popupEvents": popupEvents,
	"seenMenuTitles": seenMenuTitles,
	"seenLabels": seenLabels,
	"doActions": doActions,
	"bindingsOk": [
		getattr(appsScript, "__name__", None) == "script_activateNotificationAction",
		getattr(shiftF10Script, "__name__", None) == "script_activateNotificationAction",
		getattr(notifAppsScript, "__name__", None) == "script_activateNotificationAction",
	],
}
""",
	)
	assert value == {
		"oneActionSpoken": "Google Chrome Download done, 1 action",
		"oneActionDesc": "1 action",
		"twoActionsSpoken": "Text Editor Test Body, 2 actions",
		"twoActionsDesc": "2 actions",
		"notifDesc": "2 actions",
		"notifName": "Text Editor Body",
		"notifUnavailable": False,
		"noActionsSpoken": "No actions",
		"gesturesSent": 1,
		"popupEvents": ["pre", "post"],
		"seenMenuTitles": ["Notification actions"],
		"seenLabels": ["Reply & Edit", "Ignore"],
		"doActions": [["/msg2/reply", 0]],
		"bindingsOk": [True, True, True],
	}, value


def test_underTheMouseTheShellsUnnamedBoxesGiveWayToTheNamedControlAroundThem(tmp_path: Path):
	"""The top bar's buttons hold unnamed boxes and icons, and its labels an unnamed text: the mouse on
	one is on the named object or control around it. A control and an item named by its labels stay what
	the mouse is on even unnamed."""
	value = _run(
		tmp_path,
		r"""
button = makeObj(FakeObj, controlTypes.Role.TOGGLEBUTTON, "Activities")
box = makeObj(FakePanel, controlTypes.Role.PANEL, "", parent=button)
clockLabel = makeObj(FakeObj, controlTypes.Role.STATICTEXT, "Dec 13 12:52 AM")
clockText = makeObj(FakeObj, controlTypes.Role.STATICTEXT, "", parent=clockLabel)
dateMenu = makeObj(FakeObj, controlTypes.Role.MENU, "")


class FakeNamedByContent(gnome_shell.NamedByContent, FakeObj):
	pass


item = makeObj(FakeNamedByContent, controlTypes.Role.LISTITEM, "")
# Quick settings' toggles have no name of their own: their labels name them.
toggleClasses = []
FakeApp().chooseNVDAObjectOverlayClasses(makeObj(FakeObj, controlTypes.Role.TOGGLEBUTTON, ""), toggleClasses)
result = {
	"toggle": [cls.__name__ for cls in toggleClasses],
	"box": box.beTransparentToMouse,
	"button": button.beTransparentToMouse,
	"clockText": clockText.beTransparentToMouse,
	"clockLabel": clockLabel.beTransparentToMouse,
	"dateMenu": dateMenu.beTransparentToMouse,
	"item": item.beTransparentToMouse,
}
""",
	)
	assert value == {
		"toggle": ["NamedByContent"],
		"box": True,
		"button": False,
		"clockText": True,
		"clockLabel": False,
		"dateMenu": False,
		"item": False,
	}


def test_overviewIsSaidAsSuperOpensIt(tmp_path: Path):
	"""Super opens the overview with no keyboard focus in it, so the shell sends only showing events, some
	forty of them: the overview's, the first, is kept past the shell's limit of events per batch and
	becomes a show event, and so does any other named panel's, but no unnamed panel's. The app module
	says the overview by its name, the panel whose first child's first child's first child is the
	search entry around its text, and says no other named panel."""
	value = _run(
		tmp_path,
		r"""
import types

import core
import eventHandler
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import ROOT_PATH

core.callLater = lambda *args, **kwargs: None
core.requestPump = lambda: None
DESKTOP = Node("org.a11y.atspi.Registry", ROOT_PATH, None)
shell = Node(":1.10", ROOT_PATH, None)
stage = Node(":1.10", "/stage", None)


def node(path):
	return Node(":1.10", path, None)


overview, controls, entryBin, entry, text = (node(p) for p in ("/ov", "/ov/c", "/ov/c/b", "/ov/c/b/e", "/t"))
dash = node("/dash")
dashChild = node("/dash/0")
boxes = [node(f"/box{i}") for i in range(40)]
parents = {shell.key: DESKTOP, stage.key: shell, overview.key: stage, dash.key: stage}
roles = {shell.key: "application", stage.key: "window", overview.key: "panel", controls.key: "panel"}
roles.update({entryBin.key: "panel", entry.key: "panel", text.key: "text", dash.key: "panel"})
roles.update({dashChild.key: "panel"})
names = {shell.key: "gnome-shell", stage.key: "", overview.key: "Overview", dash.key: "Dash"}
states = {entry.key: frozenset({"focusable", "showing"}), dashChild.key: frozenset({"focusable"})}
firstChildren = {
	overview.key: controls,
	controls.key: entryBin,
	entryBin.key: entry,
	entry.key: text,
	dash.key: dashChild,
	dashChild.key: dashChild,
}
for box in boxes:
	parents[box.key] = overview
	roles[box.key] = "panel"


class Client:
	def applications(self):
		return [shell]

	def desktop(self):
		return DESKTOP

	def parent(self, n):
		return parents.get(n.key)

	def role(self, n):
		return roles[n.key]

	def name(self, n):
		return names.get(n.key, "")

	def states(self, n):
		return states.get(n.key, frozenset())

	def childAt(self, n, index):
		return firstChildren.get(n.key) if index == 0 else None

	def toolkit(self, n):
		return "clutter"

	def isHung(self, busName):
		return False


fakeClient = Client()
atspiClient._client = fakeClient
handler._waylandRules = True
handler._setForeground(None)
handler._settleStartedAt = None
handler._applicationNames.clear()
handler._roles.clear()
handler._retries.clear()
handler._rescans.clear()
handler.liveRegions.handle = lambda event: False
handler._isWithheldWhileLocked = lambda node: False
handler._shouldAccept = lambda nvdaEvent, node: True
other = Node(":1.20", "/other", None)
eventHandler.lastQueuedFocusObject = types.SimpleNamespace(node=other)

queued = []
eventHandler.queueEvent = lambda name, obj: queued.append((name, obj.node.path))
handler.eventObject = lambda n: types.SimpleNamespace(node=n)

with handler._queueLock:
	handler._queue.clear()
	handler._queue.append(("object:state-changed:showing", overview, 1, 0, None))
	handler._queue.extend(("object:state-changed:showing", box, 1, 0, None) for box in boxes)
	handler._queue.append(("object:state-changed:showing", dash, 1, 0, None))
	handler._queue.append(("object:state-changed:showing", boxes[0], 0, 0, None))
handler.pumpAll()

spoken = []
ui.message = lambda text, **kw: spoken.append(text)
gnome_shell.atspiHandler.client = lambda: fakeClient
app = FakeApp()
app._searchStatusTimer = None
passedOn = []
app.event_show(makeObj(FakeObj, controlTypes.Role.PANEL, "Overview", node=overview), lambda: passedOn.append("ov"))
# GNOME 51 can show the overview twice as Super opens it; the second would cut the first off.
app.event_show(makeObj(FakeObj, controlTypes.Role.PANEL, "Overview", node=overview), lambda: passedOn.append("ov"))
app.event_show(makeObj(FakeObj, controlTypes.Role.PANEL, "Dash", node=dash), lambda: passedOn.append("dash"))
app.event_show(makeObj(FakeObj, controlTypes.Role.TOOLTIP, "Tip", node=text), lambda: passedOn.append("tip"))
result = {"queued": queued, "spoken": spoken, "passedOn": passedOn}
""",
	)
	assert value == {
		"queued": [["show", "/ov"], ["show", "/dash"]],
		"spoken": ["Overview, type to search"],
		"passedOn": ["tip"],
	}, value


def test_theStageFocusedFromElsewhereSaysTheOverviewOrTheDesktop(tmp_path: Path):
	"""When the focus comes to GNOME Shell's stage from outside the shell, no window has the keyboard: as
	LNVDA starts in a GNOME 51 session with no window active, or as the last window closes. It says the
	overview the session opened with, or "Desktop" on an empty desktop, where it said nothing and the user
	had to move to hear anything. A focus on the stage from within the shell, as a menu closes, still says
	nothing."""
	value = _run(
		tmp_path,
		r"""
import eventHandler

gnome_shell._isSwitcherModifierHeld = lambda: False


def node(path):
	return Node(":1.10", path, None)


stageNode, group, overview, controls, entryBin, entry, text = (
	node(p) for p in ("/stage", "/g", "/g/ov", "/g/ov/c", "/g/ov/c/b", "/g/ov/c/b/e", "/g/ov/c/b/e/t")
)
children = {stageNode.key: [group], group.key: [overview], overview.key: [controls]}
firstChildren = {overview.key: controls, controls.key: entryBin, entryBin.key: entry, entry.key: text}
showing = {"overview": True}


class Client:
	def role(self, n):
		return "text" if n == text else "panel"

	def name(self, n):
		return {overview.key: "Overview", group.key: "Window group"}.get(n.key, "")

	def states(self, n):
		if n == overview:
			return frozenset({"showing"}) if showing["overview"] else frozenset()
		return frozenset({"focusable", "showing"}) if n == entry else frozenset({"showing"})

	def childAt(self, n, index):
		return firstChildren.get(n.key) if index == 0 else None


gnome_shell.atspiHandler.client = lambda: Client()
gnome_shell.childNodes = lambda n, limit=None: children.get(n.key, [])


class FakeStage(gnome_shell.Stage, FakeObj):
	pass


spoken = []
ui.message = lambda text, **kw: spoken.append(text)
stage = makeObj(FakeStage, controlTypes.Role.WINDOW, "Main stage", node=stageNode)
app = FakeApp()
app._searchStatusTimer = None


def focusStage(fromElsewhere):
	spoken.clear()
	if fromElsewhere:
		# NVDA tells the app module as the focus enters its program, before the focus event.
		app.event_appModule_gainFocus()
	app.event_gainFocus(stage, lambda: spoken.append("passed on"))
	return list(spoken)


result = {"overview": focusStage(True)}
showing["overview"] = False
result["desktop"] = focusStage(True)
result["within the shell"] = focusStage(False)
result["name"] = stage.name
""",
	)
	assert value == {
		"overview": ["Overview, type to search"],
		"desktop": ["Desktop"],
		"within the shell": [],
		"name": "Desktop",
	}


def test_overviewIsSaidWholeAsGnome51FocusesInsideIt(tmp_path: Path):
	"""GNOME 51, as Super opens the overview, shows it, then makes its stage the foreground and focuses an
	unnamed panel inside the overview's controls. The foreground no longer stops the overview's words, and
	the focus says nothing, where it said "Overview" again as its ancestor. When the focus comes first,
	it says the overview, and the show event after it does not say it again, as when the overview itself is
	focused. Past that moment the stage's foreground is NVDA's as before, and a focus left in the overview
	as it closes, no longer showing, says nothing of it."""
	value = _run(
		tmp_path,
		r"""
import time

import eventHandler
import vision

vision.handler = None
gnome_shell._isSwitcherModifierHeld = lambda: False
eventHandler.isPendingEvents = lambda *args, **kwargs: True


def node(path):
	return Node(":1.10", path, None)


stageNode, overview, controls, entryBin, entry, text, workspaces = (
	node(p) for p in ("/stage", "/ov", "/ov/c", "/ov/c/b", "/ov/c/b/e", "/ov/c/b/e/t", "/ov/c/ws")
)
parents = {
	overview.key: stageNode,
	controls.key: overview,
	entryBin.key: controls,
	entry.key: entryBin,
	text.key: entry,
	workspaces.key: controls,
}
roles = {stageNode.key: "window", text.key: "text"}
firstChildren = {overview.key: controls, controls.key: entryBin, entryBin.key: entry, entry.key: text}


class Client:
	def parent(self, n):
		return parents.get(n.key)

	def role(self, n):
		return roles.get(n.key, "panel")

	def name(self, n):
		return "Overview" if n == overview else ""

	def states(self, n):
		if n == overview and closed:
			return frozenset()
		return frozenset({"focusable", "showing"}) if n == entry else frozenset({"showing"})

	def childAt(self, n, index):
		return firstChildren.get(n.key) if index == 0 else None


closed = False
gnome_shell.atspiHandler.client = lambda: Client()
gnome_shell._panelMessageText = lambda panel: ""


class FakeStage(gnome_shell.Stage, FakeObj):
	pass


spoken = []
cancelled = []
ui.message = lambda text, **kw: spoken.append(text)
speech.cancelSpeech = lambda: cancelled.append(True)
passedOn = []
stage = makeObj(FakeStage, controlTypes.Role.WINDOW, "Main stage", node=stageNode)
overviewObj = makeObj(FakeObj, controlTypes.Role.PANEL, "Overview", node=overview)
focused = makeObj(FakePanel, controlTypes.Role.PANEL, "", states={controlTypes.State.FOCUSED}, node=workspaces)

# As GNOME 51 opens it: show, foreground, focus.
app = FakeApp()
app._searchStatusTimer = None
app.event_show(overviewObj, lambda: passedOn.append("show"))
app.event_foreground(stage, lambda: passedOn.append("foreground"))
app.event_focusEntered(overviewObj, lambda: passedOn.append("entered"))
app.event_gainFocus(focused, lambda: passedOn.append("focus"))
inOrder = {"spoken": list(spoken), "cancelled": len(cancelled), "passedOn": list(passedOn)}

# The focus before the show event.
spoken.clear()
passedOn.clear()
app = FakeApp()
app._searchStatusTimer = None
app.event_gainFocus(focused, lambda: passedOn.append("focus"))
app.event_show(overviewObj, lambda: passedOn.append("show"))
focusFirst = {"spoken": list(spoken), "passedOn": list(passedOn)}

# The overview itself focused as it opens says it once too.
spoken.clear()
app = FakeApp()
app._searchStatusTimer = None
overviewObj._states = {controlTypes.State.FOCUSED}
app.event_gainFocus(overviewObj, lambda: passedOn.append("focus"))
app.event_show(overviewObj, lambda: passedOn.append("show"))
itself = list(spoken)

# Long after the overview was said, the stage's foreground goes on to NVDA.
passedOn.clear()
app._overviewSaidAt = time.monotonic() - gnome_shell.OVERVIEW_REPEAT_SECONDS - 1
app.event_foreground(stage, lambda: passedOn.append("foreground"))
later = list(passedOn)

# As Super closes it, the overview hides before the focus moves: that focus does not say it.
spoken.clear()
passedOn.clear()
closed = True
app._overviewSaidAt = time.monotonic() - gnome_shell.OVERVIEW_REPEAT_SECONDS - 1
app.event_gainFocus(focused, lambda: passedOn.append("closing focus"))
app.event_gainFocus(overviewObj, lambda: passedOn.append("closing overview"))
app.event_focusEntered(overviewObj, lambda: passedOn.append("closing entered"))
closing = {"spoken": list(spoken), "passedOn": list(passedOn)}
result = {"inOrder": inOrder, "focusFirst": focusFirst, "itself": itself, "later": later, "closing": closing}
""",
	)
	assert value == {
		"inOrder": {"spoken": ["Overview, type to search"], "cancelled": 0, "passedOn": []},
		"focusFirst": {"spoken": ["Overview, type to search"], "passedOn": []},
		"itself": ["Overview, type to search"],
		"later": ["foreground"],
		"closing": {"spoken": [], "passedOn": []},
	}, value


def test_overviewSearchKeepsTypedCharactersAndEscapeSaysTheOverviewStillOpen(tmp_path: Path):
	"""The first result the shell selects as a character is typed follows that character, which is not
	cut off; one selected later cuts off what is being said, as before. Escape, which clears the search
	and leaves the overview open with nothing focused, says the overview again; an Escape that closes
	the overview says nothing more."""
	value = _run(
		tmp_path,
		r"""
import time
import types

import core

events = []
speech.cancelSpeech = lambda: events.append("cancel")
speech.speakObject = lambda obj, reason=None, **kw: events.append(("speak", obj.name))
ui.message = lambda text, **kw: events.append(("message", text))
api.setNavigatorObject = lambda obj, isFocus=False: True
import braille


class FakeBraille:
	def message(self, text):
		pass


braille.handler = FakeBraille()
app = FakeApp()
app._searchStatusTimer = None
nextHandler = lambda: None


def chain(top, roles):
	node = top
	for role in roles:
		node = makeObj(FakeObj, role, "", parent=node)
	return node


stage = makeObj(FakeObj, controlTypes.Role.WINDOW, "Main stage")
controls = makeObj(FakePanel, controlTypes.Role.PANEL, "", parent=stage)
entry = chain(controls, [controlTypes.Role.PANEL, controlTypes.Role.PANEL])
text = makeObj(FakeObj, controlTypes.Role.EDITABLETEXT, "", states={controlTypes.State.FOCUSED}, parent=entry)
text.appModule = app
api.getFocusObject = lambda: text
grid = chain(controls, [controlTypes.Role.PANEL] * 7)

app.event_typedCharacter(text, nextHandler, ch="a")
first = makeObj(FakeObj, controlTypes.Role.BUTTON, "Files", states={controlTypes.State.SELECTED}, parent=grid)
app.event_stateChange(first, nextHandler)
afterTyping = list(events)

events.clear()
app._typedAt = time.monotonic() - 5
second = makeObj(FakeObj, controlTypes.Role.BUTTON, "Settings", states={controlTypes.State.SELECTED}, parent=grid)
app.event_stateChange(second, nextHandler)
later = list(events)

# Escape: the text's node lies four levels below the overview, whose first children lead to the entry.
from linuxPlatform.atspi.client import Node

nodes = {p: Node(":1.10", p, None) for p in ("/ov", "/ov/c", "/ov/c/b", "/ov/c/b/e", "/ov/c/b/e/t")}
parentOf = {"/ov/c": "/ov", "/ov/c/b": "/ov/c", "/ov/c/b/e": "/ov/c/b", "/ov/c/b/e/t": "/ov/c/b/e"}
childOf = {v: k for k, v in parentOf.items()}
showing = {"/ov": True}


class Client:
	def parent(self, n):
		p = parentOf.get(n.path)
		return nodes[p] if p else None

	def childAt(self, n, index):
		c = childOf.get(n.path) if index == 0 else None
		return nodes[c] if c else None

	def role(self, n):
		return "text" if n.path.endswith("/t") else "panel"

	def name(self, n):
		return "Overview" if n.path == "/ov" else ""

	def states(self, n):
		found = {"focusable"} if n.path.endswith("/e") else set()
		if showing.get(n.path):
			found.add("showing")
		return frozenset(found)


gnome_shell.atspiHandler.client = lambda: Client()
text.node = nodes["/ov/c/b/e/t"]
sent = []
later_calls = []
core.callLater = lambda ms, fn, *args: later_calls.append((fn, args))
gesture = types.SimpleNamespace(send=lambda: sent.append("escape"))
events.clear()
app.script_escape(gesture)
for fn, args in later_calls:
	fn(*args)
cleared = list(events)

events.clear()
later_calls.clear()
showing["/ov"] = False
app.script_escape(gesture)
for fn, args in later_calls:
	fn(*args)
closed = list(events)

result = {"afterTyping": afterTyping, "later": later, "sent": sent, "cleared": cleared, "closed": closed}
""",
	)
	assert value == {
		"afterTyping": [["speak", "Files"]],
		"later": ["cancel", ["speak", "Settings"]],
		"sent": ["escape", "escape"],
		"cleared": [["message", "Overview, type to search"]],
		"closed": [],
	}, value


def test_overviewWordsServeGnomeShellOnWaylandAlone(tmp_path: Path):
	""" "Overview, type to search" is the GNOME Shell app module's, which serves the gnome-shell process
	alone, and only in a Wayland session: an X session's shell is read as before, and MATE's and Plasma's
	programs, which are other processes, never meet it. GNOME 46 (Ubuntu 24.04) and 51 (Ubuntu 26.10)
	both leave nothing focused in the overview, and take what is typed into its search."""
	value = _run(
		tmp_path,
		r"""
import os
import appModuleHandler
import appModules
from linuxPlatform import displayServer, processes

bundled = os.path.dirname(appModules.__file__)
usable = {}
for wayland in (True, False):
	displayServer.isWayland = lambda wayland=wayland: wayland
	usable["wayland" if wayland else "x11"] = processes.isAppModuleUsable(
		"gnome_shell", gnome_shell.__file__, bundled
	)
served = {
	name: appModuleHandler._getPossibleAppModuleNamesForExecutable(name)
	for name in ("gnome-shell", "marco", "caja", "plasmashell", "kwin_wayland")
}
result = {"usable": usable, "gnomeShellServes": [n for n, names in served.items() if "gnome_shell" in names]}
""",
	)
	assert value == {"usable": {"wayland": True, "x11": False}, "gnomeShellServes": ["gnome-shell"]}, value
