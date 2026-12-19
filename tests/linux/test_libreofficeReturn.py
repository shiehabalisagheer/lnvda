# A part of Linda, a fork of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""LibreOffice under GTK draws its menus and dialogs in windows of their own, so the focus going back
to the document after one comes as the document window being the foreground again, after its root
pane, named after the window, had the focus for a moment. Only the control that has the focus is said
then, as NVDA says on Windows: neither the window's title, nor the document and sheet around the cell
again, nor the cell twice. Coming back from another program is said as usual."""

from pathlib import Path

import harness
from test_libreoffice import PREAMBLE

CODE = (
	PREAMBLE
	+ """
import types

from appModules import soffice
from controlTypes import Role

app = object.__new__(soffice.AppModule)
events = []


def obj(role, key, name=""):
	return types.SimpleNamespace(role=role, node=types.SimpleNamespace(key=(":1.6", key)), name=name, parent=None)


frame = obj(Role.FRAME, "/frame", "Untitled 1 - LibreOffice Calc")
document = obj(Role.DOCUMENT, "/doc")
sheet = obj(Role.TABLE, "/sheet")
cell = obj(Role.TABLECELL, "/b1", "B1")
rootPane = obj(Role.ROOTPANE, "/root", "Untitled 1 - LibreOffice Calc")
item = obj(Role.RADIOMENUITEM, "/menu/normal", "Normal")
menuWindow = obj(Role.FRAME, "/menu", "Untitled 1 - LibreOffice Calc")
state = {"focus": cell, "foreground": frame, "ancestors": [frame, document, sheet]}
api.getFocusObject = lambda: state["focus"]
api.getForegroundObject = lambda: state["foreground"]
api.getFocusAncestors = lambda: state["ancestors"]


def handled(name, target):
	def nextHandler():
		events.append((name, target.name or target.role.name))

	return nextHandler


def foreground(target):
	app.event_foreground(target, handled("foreground", target))


def entered(target):
	app.event_focusEntered(target, handled("focusEntered", target))


def gain(target, ancestors, fg=frame):
	state["focus"], state["foreground"], state["ancestors"] = target, fg, ancestors
	app.event_gainFocus(target, handled("gainFocus", target))


# The first time in the document, from elsewhere: all is said.
app.event_appModule_gainFocus()
state["focus"] = cell
foreground(frame)
entered(document)
entered(sheet)
gain(cell, [frame, document, sheet])
first = list(events)

# A menu opens: its window, titled after the document's, is not said.
events.clear()
state["focus"] = item
foreground(menuWindow)
entered(menuWindow)
gain(item, [menuWindow], fg=menuWindow)
menu = list(events)

# Escape: the root pane, then the cell, then the root pane and the cell again.
events.clear()
state["focus"] = rootPane
foreground(frame)
gain(rootPane, [frame], fg=frame)
entered(document)
entered(sheet)
gain(cell, [frame, document, sheet])
gain(rootPane, [frame], fg=frame)
gain(cell, [frame, document, sheet])
back = list(events)

# Another program, then back after a while.
events.clear()
app.event_appModule_loseFocus()
app._leftAt -= 5
app.event_appModule_gainFocus()
state["focus"] = cell
foreground(frame)
entered(document)
gain(cell, [frame, document, sheet])
elsewhere = list(events)
result = {"first": first, "menu": menu, "back": back, "elsewhere": elsewhere}
"""
)


def test_goingBackToTheDocumentSaysOnlyTheFocus(tmp_path: Path):
	done = harness.runChild(tmp_path, CODE, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"first": [
			["foreground", "Untitled 1 - LibreOffice Calc"],
			["focusEntered", "DOCUMENT"],
			["focusEntered", "TABLE"],
			["gainFocus", "B1"],
		],
		"menu": [["gainFocus", "Normal"]],
		"back": [["gainFocus", "B1"]],
		"elsewhere": [
			["foreground", "Untitled 1 - LibreOffice Calc"],
			["focusEntered", "DOCUMENT"],
			["gainFocus", "B1"],
		],
	}, done.value
