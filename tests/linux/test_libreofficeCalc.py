"""LibreOffice Calc read through AT-SPI with stand-ins for the client: selecting cells, typing in a
cell and returning to the sheet."""

from pathlib import Path

import harness
from test_libreoffice import PREAMBLE

SHEET = """
app = fake.add(ROOT_PATH, FakeInfo(role="application", name="soffice.bin"))
frame = fake.add(
	"/lo/calc_frame",
	FakeInfo(role="frame", name="Untitled 1 - LibreOffice Calc", states={"active", "enabled", "sensitive", "showing", "visible"}, parent=app),
)
doc = fake.add(
	"/lo/calc_doc",
	FakeInfo(role="document spreadsheet", name="Untitled 1", states={"enabled", "focusable", "showing", "visible"}, parent=frame),
)
sheet = fake.add(
	"/lo/sheet",
	FakeInfo(
		role="table",
		name="Sheet Sheet1",
		states={"enabled", "focusable", "manages-descendants", "sensitive", "showing", "visible"},
		interfaces={"Accessible", "Component", "Selection", "Table"},
		parent=doc,
		tableSize=(100, 26),
	),
)
def addCell(name, pos):
	node = fake.add(
		"/lo/cell/" + name,
		FakeInfo(
			role="table cell",
			name=name,
			states={"enabled", "focusable", "selectable", "sensitive", "showing", "visible"},
			interfaces={"Accessible", "Component", "TableCell", "Text", "Value"},
			parent=sheet,
			cellPos=pos,
			cellTable=sheet,
			caretOffset=-1,
		),
	)
	fake.nodes[sheet].cells[pos] = node
	return node
a1 = addCell("A1", (0, 0))
a2 = addCell("A2", (1, 0))
b2 = addCell("B2", (1, 1))
handler._setForeground(frame)
core.callLater = lambda delay, func, *args, **kwargs: func(*args, **kwargs)

def focus(node):
	fake.nodes[node].states.add("focused")
	obj = AtSpi(node=node)
	eventHandler.executeEvent("gainFocus", obj)
	return obj
"""


def test_calcSelectingCellsSpeaksTheSelection(tmp_path: Path):
	"""Shift with the arrows selects cells, which Calc reports with no event that is spoken."""
	code = (
		PREAMBLE
		+ "import core\n"
		+ SHEET
		+ """
cellObj = focus(a1)

def press(name, selected):
	gesture = keyboardHandler.KeyboardInputGesture.fromName(name)
	def send():
		fake.nodes[sheet].selectedChildren = selected
		fake.nodes[sheet].selectedCount = len(selected)
	gesture.send = send
	spoken.clear()
	script = cellObj.getScript(gesture)
	script(gesture)
	return list(spoken)

result = {
	"range": press("shift+downArrow", [a1, a2]),
	"block": press("shift+rightArrow", [a1, b2]),
	"single": press("shift+upArrow", [a1]),
}
"""
	)
	done = harness.runChild(tmp_path, code, timeout=30)
	done.assertClean()
	v = done.value
	assert any("A1 through A2 selected" in s for s in v["range"]), v
	assert any("A1 through B2 selected" in s for s in v["block"]), v
	assert any("A1" in s for s in v["single"]) and not any("through" in s for s in v["single"]), v


def test_calcTypingInACellAndEnterSpeakOnlyTheCell(tmp_path: Path):
	"""Typing into a cell does not read the cell's edit panel, and Enter does not read the sheet."""
	code = (
		PREAMBLE
		+ "import core\n"
		+ SHEET
		+ """
focus(a1)
panel = fake.add(
	"/lo/cell/editPanel",
	FakeInfo(role="panel", name="Cell A1", states={"enabled", "sensitive", "showing", "visible"}, parent=doc),
)
para = fake.add(
	"/lo/cell/editPara",
	FakeInfo(
		role="paragraph",
		states={"active", "editable", "enabled", "focusable", "multi-line", "sensitive", "showing", "visible"},
		interfaces={"Accessible", "Component", "Text", "EditableText"},
		parent=panel,
		text="4",
		caretOffset=1,
	),
)
fake.nodes[a1].states.discard("focused")
spoken.clear()
focus(para)
typing = list(spoken)

fake.nodes[para].states.discard("focused")
spoken.clear()
# Calc gives the sheet focus and at once moves it to the next cell, so the cell is what gains it.
focus(a2)
enter = list(spoken)

result = {"typing": typing, "enter": enter}
"""
	)
	done = harness.runChild(tmp_path, code, timeout=30)
	done.assertClean()
	v = done.value
	assert not any("Cell A1" in s for s in v["typing"]), v
	assert not any("Sheet1" in s for s in v["enter"]), v
	assert any("A2" in s for s in v["enter"]), v


def test_calcCellKeysGoToCalcUntilTheCellIsEdited(tmp_path: Path):
	"""On a cell that is not being edited, the keys NVDA reads text with go to Calc as they are, so that
	Delete clears the cell and Backspace starts an edit, and NVDA reads no text over them. Once the cell
	is edited, Backspace and Delete say the character they remove, as in any edit field."""
	code = (
		PREAMBLE
		+ "import core\n"
		+ SHEET
		+ """
node = fake.nodes[a1]
node.text = "Alpha"
node.states.update({"editable", "multi-line"})
cell = focus(a1)
KEYS = ("backspace", "delete", "control+backspace", "control+delete", "alt+downArrow", "alt+upArrow", "control+b")


def press(name, then=lambda: None):
	spoken.clear()
	sent = []
	gesture = keyboardHandler.KeyboardInputGesture.fromName(name)

	def send():
		sent.append(name)
		then()

	gesture.send = send
	script = cell.getScript(gesture)
	assert script is not None, name
	script(gesture)
	return {"sent": sent, "spoken": list(spoken)}


notEditing = {name: press(name) for name in KEYS}


def removeBefore():
	node.text = node.text[: node.caretOffset - 1] + node.text[node.caretOffset :]
	node.caretOffset -= 1


def removeAt():
	node.text = node.text[: node.caretOffset] + node.text[node.caretOffset + 1 :]


# F2, or a key typed into the cell, starts the edit: Calc makes the cell active and gives it a caret.
node.states.add("active")
node.caretOffset = 2
cell.event_caret()
editing = {"backspace": press("backspace", removeBefore), "delete": press("delete", removeAt)}
result = {"notEditing": notEditing, "editing": editing, "text": node.text}
"""
	)
	done = harness.runChild(tmp_path, code, timeout=30)
	done.assertClean()
	v = done.value
	for name, pressed in v["notEditing"].items():
		assert pressed == {"sent": [name], "spoken": []}, (name, pressed)
	# "Alpha" with the caret after "Al": Backspace removes the l, and Delete then the p after the caret.
	assert v["text"] == "Aha", v
	assert v["editing"]["backspace"]["sent"] == ["backspace"], v
	assert v["editing"]["backspace"]["spoken"] == ["l"], v
	assert v["editing"]["delete"]["sent"] == ["delete"], v
	assert v["editing"]["delete"]["spoken"] == ["h"], v
