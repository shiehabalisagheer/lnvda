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
