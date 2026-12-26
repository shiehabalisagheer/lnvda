# A part of Linda, a fork of NonVisual Desktop Access (NVDA)
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""The word said as typing ends it, after a backspace corrected one of its characters.

Typing "احمج", removing the ج with Backspace and typing د said only "د" at the space in a terminal:
moving the caret after the backspace forgot the word, and only what was typed after it was said. The word now goes on from what the field
holds before the caret, so the space says "احمد". On Linux the typed backspace comes from the field's
own deletion, before or after the backspace's script has taken the word again, and removes nothing more.

	nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_typedWordAfterBackspace.py
"""

import time
from pathlib import Path

import harness
import pytest

#: Seconds between keys, as a person types: NVDA has spoken each character before the next key.
KEY_GAP = 0.5

PRELUDE = r"""
import NVDAHelper  # noqa: F401
import languageHandler

languageHandler.setLanguage("en")
import api
import braille
import config
import editableText
import speech
import textInfos
from config.configFlags import TypingEcho
from speech import speech as speechModule
from textInfos.offsets import OffsetsTextInfo

speechModule._speechState = speechModule.SpeechState()
config.conf["keyboard"]["speakTypedWords"] = TypingEcho.ALWAYS.value
config.conf["keyboard"]["speakTypedCharacters"] = TypingEcho.OFF.value
words = []
speechModule.speakText = lambda text, *args, **kwargs: words.append(text)
speech.speakSpelling = lambda *args, **kwargs: None
speech.speakMessage = lambda *args, **kwargs: None
protected = [False]
api.isTypingProtected = lambda: protected[0]
editableText.review.handleCaretMove = lambda info: None
braille.handler = type("Braille", (), {"handleCaretMove": lambda self, obj: None})()


class Field:
	text = ""
	caret = 0


class Info(OffsetsTextInfo):
	def _getStoryText(self):
		return Field.text

	def _getStoryLength(self):
		return len(Field.text)

	def _getCaretOffset(self):
		return Field.caret

	def _getLineOffsets(self, offset):
		start = Field.text.rfind("\n", 0, offset) + 1
		end = Field.text.find("\n", offset)
		return start, len(Field.text) if end < 0 else end


class Text(editableText.EditableText):
	def makeTextInfo(self, position):
		return Info(self, position)

	def _hasCaretMoved(self, bookmark, **kwargs):
		return True, self.makeTextInfo(textInfos.POSITION_CARET)


class Backspace:
	def send(self):
		Field.text = Field.text[: Field.caret - 1] + Field.text[Field.caret :]
		Field.caret -= 1


field = object.__new__(Text)
field._propertyCache = {}


def type_(chars):
	for ch in chars:
		Field.text = Field.text[: Field.caret] + ch + Field.text[Field.caret :]
		Field.caret += 1
		speech.speakTypedCharacters(ch)


def backspace(typedFirst=False):
	if typedFirst:
		Field.text = Field.text[: Field.caret - 1] + Field.text[Field.caret :]
		Field.caret -= 1
		speech.speakTypedCharacters("\b")
		Field.text, Field.caret = Field.text + "ج", Field.caret + 1
	field._backspaceScriptHelper(textInfos.UNIT_CHARACTER, Backspace())
	if not typedFirst:
		speech.speakTypedCharacters("\b")


def word(prefix="", typedFirst=False):
	words.clear()
	speech.clearTypedWordBuffer()
	Field.text, Field.caret = prefix, len(prefix)
	type_("احمج")
	backspace(typedFirst)
	type_("د ")
	return list(words)
"""


def _run(tmp_path: Path, body: str):
	done = harness.runChild(tmp_path, PRELUDE + body, timeout=60)
	assert done.error is None, f"{done.error}\n{done.stderr[-4000:]}"
	return done.value


def test_theWordCorrectedWithBackspaceIsSaidWhole(tmp_path: Path):
	value = _run(
		tmp_path,
		r"""
result = {
	"typed backspace after": word(),
	"typed backspace before": word(typedFirst=True),
	"after other words": word("مرحبا يا "),
}
# Two backspaces, then the word typed on.
words.clear()
speech.clearTypedWordBuffer()
Field.text, Field.caret = "", 0
type_("hellp")
for _ in range(2):
	field._backspaceScriptHelper(textInfos.UNIT_CHARACTER, Backspace())
	speech.speakTypedCharacters("\b")
type_("lo ")
result["two backspaces"] = list(words)
# A password field's word is never taken from its text, and is never said.
protected[0] = True
result["protected"] = word()
""",
	)
	assert value == {
		"typed backspace after": ["احمد"],
		"typed backspace before": ["احمد"],
		"after other words": ["احمد"],
		"two backspaces": ["hello"],
		"protected": [],
	}


#: A word typed with a mistake at its end, the letter typed after Backspace removed it, and the word
#: then said. Arabic is left to the test in NVDA's own process: xdotool types a letter the rig's layout
#: lacks on a key with no name, which NVDA does not take for typing.
WORDS = [("hellp", "o", "hello")]


def typeCorrected(desktop, typed: str, fix: str) -> None:
	"""Type typed, Backspace, fix and a space, at a person's pace."""
	for key in [*typed, "BackSpace", *fix, "space"]:
		if key in ("BackSpace", "space"):
			desktop.press(key)
		else:
			desktop.typeText(key)
		time.sleep(KEY_GAP)


@pytest.mark.parametrize(("typed", "fix", "word"), WORDS)
@pytest.mark.parametrize("toolkit", ["gtk3", "gtk4"])
def test_aGtkEntrySaysTheCorrectedWord(tmp_path: Path, toolkit: str, typed: str, fix: str, word: str):
	"""In a GTK entry, with typed words spoken: "hellp", Backspace, "o" and a space say "hello", where
	they said "o"."""
	import desktopSession
	from desktopSession import DesktopSession, findField
	from textSession import WINDOW_TITLE, TextSession

	with DesktopSession(tmp_path / "desktop") as desktop:
		TextSession(desktop, tmp_path / "text", toolkit)
		Atspi = desktopSession._atspi()
		assert Atspi.EditableText.set_text_contents(findField(WINDOW_TITLE, "entry"), "")
		mark = desktop.mark()
		desktop.press("Insert+3")
		desktop.expect("Speak typed words…", since=mark)
		mark = desktop.mark()
		typeCorrected(desktop, typed, fix)
		desktop.expect(word, since=mark)
		assert "o" not in desktop.spokenSince(mark)[-2:], desktop.spokenSince(mark)
		desktop.close()


@pytest.mark.parametrize(("typed", "fix", "word"), WORDS)
def test_aFirefoxFieldSaysTheCorrectedWord(tmp_path: Path, typed: str, fix: str, word: str):
	"""The same in an input of a page in Firefox."""
	from desktopSession import DesktopSession
	from test_deletedCharacter import firefoxFields

	with DesktopSession(tmp_path / "desktop") as desktop:
		fields = firefoxFields(desktop)
		fields.focusField("entry")
		mark = desktop.mark()
		desktop.press("Insert+3")
		desktop.expect("Speak typed words…", since=mark)
		mark = desktop.mark()
		typeCorrected(desktop, typed, fix)
		desktop.expect(word, since=mark)
		desktop.close()


@pytest.mark.parametrize(("typed", "fix", "word"), WORDS)
def test_aTerminalSaysTheCorrectedWord(tmp_path: Path, typed: str, fix: str, word: str):
	"""The same at the shell's prompt in a VTE terminal, where the shell redraws the line after
	Backspace."""
	import desktopSession
	from desktopSession import DesktopSession

	config = harness.HERE / "fixtures" / "sessionConfig" / "nvda.ini"
	title = "Terminal fixture"
	with DesktopSession(tmp_path / "desktop") as desktop:
		desktop.startApp(desktop.fixture("terminal"), title=title)
		desktopSession.activate(title)
		desktop.startNVDA(config)
		desktop.expect(title, "terminal $", since=0, timeout=60)
		mark = desktop.mark()
		desktop.press("Insert+3")
		desktop.expect("Speak typed words…", since=mark)
		mark = desktop.mark()
		typeCorrected(desktop, typed, fix)
		desktop.expect(word, since=mark)
		desktop.close()
