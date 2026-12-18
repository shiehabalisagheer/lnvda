# A part of Linda, a fork of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

from pathlib import Path

import harness
from test_libreoffice import PREAMBLE

SAY_ALL_CHILD = (
	PREAMBLE
	+ """
from linuxPlatform.atspi.client import Relation
from speech import sayAll as sayAllModule

app = fake.add(ROOT_PATH, FakeInfo(role="application", name="soffice.bin"))
frame = fake.add(
	"/lo/frame",
	FakeInfo(
		role="frame",
		name="Untitled 1 - LibreOffice Writer",
		states={"active", "enabled", "sensitive", "showing", "visible"},
		parent=app,
	),
)
doc = fake.add(
	"/lo/doc",
	FakeInfo(
		role="document text",
		states={"editable", "enabled", "focusable", "manages-descendants", "showing", "visible"},
		interfaces={"Accessible", "Component", "Document", "Text"},
		parent=frame,
	),
)
pStates = {"editable", "enabled", "focusable", "multi-line", "sensitive", "showing", "visible"}
paragraphs = []
for i, words in enumerate(["First paragraph.", "", "Third paragraph."]):
	paragraphs.append(
		fake.add(
			f"/lo/p{i}",
			FakeInfo(
				role="paragraph",
				states=set(pStates | ({"focused"} if i == 0 else set())),
				interfaces={"Accessible", "Component", "Text", "EditableText"},
				parent=doc,
				text=words,
				caretOffset=0 if i == 0 else -1,
			),
		)
	)
flowsTo = dict(zip(paragraphs, paragraphs[1:]))
fake.relations = lambda node: [Relation("flows-to", [flowsTo[node]])] if node in flowsTo else []


class Reader:
	MAX_FLOWS_TO_SKIPPED = sayAllModule._TextReader.MAX_FLOWS_TO_SKIPPED
	_flowOn = sayAllModule._TextReader._flowOn


first = AtSpi(node=paragraphs[0])
reader = Reader()
reader.reader = first.makeTextInfo(textInfos.POSITION_LAST)
flowedOn = reader._flowOn()
afterBlank = (reader.reader.obj.node.path, reader.reader.text)
flowedPastEnd = reader._flowOn()

sayAllModule.SayAllHandler.isRunning = lambda: True
spoken.clear()
first.reportFocus()
focusDuringSayAll = list(spoken)
sayAllModule.SayAllHandler.isRunning = lambda: False
spoken.clear()
first.reportFocus()
focusOtherwise = list(spoken)

result = {
	"optsIn": getattr(first, "sayAllFollowsFlowsTo", False),
	"flowedOn": flowedOn,
	"afterBlank": afterBlank,
	"flowedPastEnd": flowedPastEnd,
	"focusDuringSayAll": focusDuringSayAll,
	"focusOtherwise": focusOtherwise,
}
"""
)


def test_writerSayAllReadsOnIntoTheNextParagraphs(tmp_path: Path):
	"""Writer gives each paragraph its own text and links them with flows-to relations. Say all goes
	on from one paragraph into the next with text, passing over blank ones, and stops after the last.
	Writer reports each move of the caret by say all as a change of focus, which stays quiet while
	say all reads."""
	done = harness.runChild(tmp_path, SAY_ALL_CHILD, timeout=30)
	done.assertClean()
	v = done.value
	assert v["optsIn"] is True, v
	assert v["flowedOn"] is True, v
	assert v["afterBlank"] == ["/lo/p2", "Third paragraph."], v
	assert v["flowedPastEnd"] is False, v
	assert v["focusDuringSayAll"] == [], v
	assert v["focusOtherwise"] == ["First paragraph."], v
