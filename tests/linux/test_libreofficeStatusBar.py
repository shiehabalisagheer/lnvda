# A part of Linda, a fork of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

from pathlib import Path

import harness
from test_libreoffice import PREAMBLE

STATUS_BAR_CHILD = (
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
outer = fake.add("/lo/outer", FakeInfo(role="panel", parent=frame))
inner = fake.add("/lo/inner", FakeInfo(role="panel", parent=outer))
rootPane = fake.add("/lo/root", FakeInfo(role="root pane", parent=inner))
bar = fake.add("/lo/bar", FakeInfo(role="status bar", parent=rootPane))
for i, words in enumerate(["", "Page 1 of 1", "3 words, 21 characters", "", "English (USA)", "100%"]):
	fake.add(
		f"/lo/bar/{i}",
		FakeInfo(
			role="label",
			interfaces={"Accessible", "Component", "Text"},
			parent=bar,
			text=words,
		),
	)

frameObj = AtSpi(node=frame)
api.setForegroundObject(frameObj)
statusBar = frameObj.appModule.statusBar
result = {
	"found": statusBar is not None and statusBar.role.name,
	"text": api.getStatusBarText(statusBar) if statusBar is not None else None,
}
"""
)


def test_writerStatusBarReadsItsFields(tmp_path: Path):
	"""Under GTK, Writer's status bar sits inside two panels and a root pane, and each of its
	fields is a label with no name whose words are in its text. NVDA+End reads those fields."""
	done = harness.runChild(tmp_path, STATUS_BAR_CHILD, timeout=30)
	done.assertClean()
	v = done.value
	assert v["found"] == "STATUSBAR", v
	assert v["text"] == "Page 1 of 1 3 words, 21 characters English (USA) 100%", v
