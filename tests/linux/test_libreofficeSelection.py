# A part of Linda, a fork of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

from pathlib import Path

import harness
from test_libreoffice import PREAMBLE

SELECTION_CHILD = (
	PREAMBLE
	+ """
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
para = fake.add(
	"/lo/p0",
	FakeInfo(
		role="paragraph",
		states={"editable", "enabled", "focusable", "focused", "multi-line", "multiselectable", "showing", "visible"},
		interfaces={"Accessible", "Component", "Text", "EditableText"},
		parent=doc,
		text="First paragraph here.",
		caretOffset=0,
	),
)
paraObj = AtSpi(node=para)
api.setFocusObject(paraObj)
fake.nodes[para].states.add("selected")
spoken.clear()
paraObj.event_stateChange()
whenSelected = list(spoken)
fake.nodes[para].states.discard("selected")
spoken.clear()
paraObj.event_stateChange()
whenUnselected = list(spoken)
fake.nodes[para].states.add("selected")

result = {
	"states": sorted(s.name for s in AtSpi(node=para).states),
	"whenSelected": whenSelected,
	"whenUnselected": whenUnselected,
}
"""
)


def test_writerParagraphSaysNothingAsTheSelectionGrowsIntoIt(tmp_path: Path):
	"""Writer marks the focused paragraph selected while text in it is selected, and every paragraph
	multi-selectable. NVDA speaks the selected text; the paragraph's states said "selected editable"
	after it, and "editable" as the selection went."""
	done = harness.runChild(tmp_path, SELECTION_CHILD, timeout=30)
	done.assertClean()
	v = done.value
	assert "SELECTED" not in v["states"] and "MULTISELECTABLE" not in v["states"], v
	assert "EDITABLE" in v["states"], v
	assert v["whenSelected"] == [], v
	assert v["whenUnselected"] == [], v
