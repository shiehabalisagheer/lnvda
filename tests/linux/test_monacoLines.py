"""A line of VS Code's editor is a line of its text, so that the arrows read one line, not the whole file.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_monacoLines.py

Chromium gives the element that holds Monaco's caret its whole text as one line, so the up and down
arrows read every line VS Code had written there; its lines are read from the text instead. Another
Chromium editor keeps Chromium's own lines.
"""

from pathlib import Path

import harness

TEXT = "def digits():\n    return 1234\n\nprint(digits())\n"

#: Run under harness.runChild with MONACO and TEXT set: the line AtspiTextInfo gives each offset, and
#: the lines moving by line from the start reads, where Chromium gives the whole text as the line.
LINES_CHILD = r"""
# Enters NVDA's import cycle where core.main does.
import NVDAHelper  # noqa: F401
import textInfos
from textInfos.offsets import Offsets
from NVDAObjects.AtSpi.textInfo import AtspiTextInfo


class WholeTextIsTheLine:
	unit = "codepoints"

	def characterCount(self):
		return len(TEXT)

	def text(self, start, end):
		return TEXT[start : len(TEXT) if end < 0 else end]

	def stringAtOffset(self, offset, granularity):
		assert granularity == "line", granularity
		return (0, len(TEXT), TEXT)


class Editor:
	isProtected = False
	toolkit = "Chromium"
	_isMonacoEditor = MONACO


class Info(AtspiTextInfo):
	def _get_textSource(self):
		return WholeTextIsTheLine()


editor = Editor()
lines = []
for offset in range(len(TEXT) + 1):
	info = Info(editor, Offsets(offset, offset))
	info.expand(textInfos.UNIT_LINE)
	lines.append(info.text)
info = Info(editor, Offsets(0, 0))
moved = []
while info.move(textInfos.UNIT_LINE, 1) and len(moved) <= len(TEXT):
	line = info.copy()
	line.expand(textInfos.UNIT_LINE)
	moved.append(line.text)
result = {"lines": lines, "moved": moved}
"""


def run(tmp_path: Path, monaco: bool) -> dict:
	done = harness.runChild(tmp_path, f"MONACO = {monaco!r}\nTEXT = {TEXT!r}\n" + LINES_CHILD, timeout=120)
	done.assertClean()
	return done.value


def test_vsCodesEditorReadsALineAtATime(tmp_path: Path):
	found = run(tmp_path, monaco=True)
	expected = []
	for line in TEXT.splitlines(keepends=True):
		expected += [line] * len(line)
	# The caret after the last newline is on the empty line VS Code shows there.
	assert found["lines"] == [*expected, ""]
	assert found["moved"] == ["    return 1234\n", "\n", "print(digits())\n", ""]


def test_anotherChromiumEditorKeepsChromiumsLines(tmp_path: Path):
	found = run(tmp_path, monaco=False)
	assert set(found["lines"][: len(TEXT)]) == {TEXT}
