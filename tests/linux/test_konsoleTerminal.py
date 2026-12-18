"""Konsole's terminal read as a screen of rows, with stand-ins for its accessible.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_konsoleTerminal.py

Konsole counts its cells as row times columns plus column, with its cursor in the screen's rows, but
reads text out of its scrollback and screen together, a line at a time with a newline after each and a
wrapped line whole, and answers no line at an offset: NVDA read nothing of it. The screen is the rows
below as many scrollback rows as its scroll bar moves over.
"""

from pathlib import Path

import harness

KONSOLE_CHILD = """
# First, which settles the import cycle that api's own imports enter.
import eventHandler  # noqa: F401
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi.client import Node
from NVDAObjects.AtSpi import terminal

COLUMNS, LINES = 10, 4
terminalNode = Node(":1.40", "/terminal", None)
barNode = Node(":1.40", "/terminal/bar", None)


class Konsole:
	\"\"\"Lines of the scrollback and the screen, each a row unless it wraps, read as Konsole reads them.\"\"\"

	def __init__(self, lines, history, cursor):
		self.lines = lines
		self.history = history
		self.cursor = cursor

	def rows(self):
		rows = []
		for line in self.lines:
			parts = [line[i : i + COLUMNS] for i in range(0, max(len(line), 1), COLUMNS)]
			for index, part in enumerate(parts):
				rows.append((part, index < len(parts) - 1))
		return rows

	def text(self, start, end):
		rows = self.rows()
		out = []
		firstRow, firstColumn = divmod(start, COLUMNS)
		lastRow, lastColumn = divmod(end, COLUMNS)
		for row in range(firstRow, lastRow + 1):
			text, wraps = rows[row] if row < len(rows) else ("", False)
			fromColumn = firstColumn if row == firstRow else 0
			toColumn = lastColumn + 1 if row == lastRow else COLUMNS
			out.append(text[fromColumn:toColumn])
			if not wraps and toColumn > len(text):
				out.append("\\n")
		return "".join(out)


class Client:
	def children(self, node):
		return [barNode] if node == terminalNode else []

	def role(self, node):
		return "scroll bar"

	def value(self, node):
		return (konsole.history, 0.0, float(konsole.history), "")


atspiClient._client = Client()
base = terminal.TextSource
base.characterCount = lambda self: COLUMNS * LINES
base.text = lambda self, start, end: konsole.text(start, end)
base.caretOffset = lambda self: konsole.cursor[0] * COLUMNS + konsole.cursor[1]
base.characterExtents = lambda self, cell: (cell % COLUMNS * 8, cell // COLUMNS * 17, 8, 17)
base.offsetAtPoint = lambda self, x, y: y // 17 * COLUMNS + x // 8


def read():
	source = terminal.KonsoleTextSource(terminalNode, "Qt")
	caret = source.caretOffset()
	line = source.stringAtOffset(caret, "line")
	return {
		"text": source.text(0, -1),
		"caret": caret,
		"line": list(line),
		"extents": list(source.characterExtents(caret)),
		"atPoint": source.offsetAtPoint(8 * 2 + 1, 17 + 1),
	}


result = {}
konsole = Konsole(["$ echo hi", "hi", "$ "], history=0, cursor=(2, 2))
result["fresh"] = read()
konsole = Konsole(["one", "two", "three", "$ ls", "a b", "$ x"], history=2, cursor=(3, 3))
result["scrolled"] = read()
konsole = Konsole(["$ echo 0123456789", "x"], history=0, cursor=(2, 1))
result["wrapped"] = read()
result["columns"] = terminal.konsoleColumns(COLUMNS * LINES, lambda cell: cell // COLUMNS)
result["oneRow"] = terminal.konsoleColumns(7, lambda cell: 0)
"""


def test_konsolesScreenIsReadByRows(tmp_path: Path) -> None:
	"""The screen is read below the scrollback, a row to a line and a wrapped line cut into its rows,
	with the caret, its line and its place on the screen where the cursor is."""
	done = harness.runChild(tmp_path, KONSOLE_CHILD, prepare="config", timeout=60)
	done.assertClean()
	v = done.value
	assert v["fresh"] == {
		"text": "$ echo hi\nhi\n$ \n\n",
		"caret": 15,
		"line": [13, 16, "$ \n"],
		"extents": [16, 34, 8, 17],
		"atPoint": 12,
	}, v["fresh"]
	assert v["scrolled"]["text"] == "three\n$ ls\na b\n$ x\n", v["scrolled"]
	assert v["scrolled"]["caret"] == 18, v["scrolled"]
	assert v["scrolled"]["line"] == [15, 19, "$ x\n"], v["scrolled"]
	assert v["wrapped"]["text"] == "$ echo 012\n3456789\nx\n\n", v["wrapped"]
	assert v["wrapped"]["caret"] == 20, v["wrapped"]
	assert v["wrapped"]["line"] == [19, 21, "x\n"], v["wrapped"]
	assert v["columns"] == 10, v
	assert v["oneRow"] == 7, v
