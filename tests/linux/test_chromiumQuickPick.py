"""A quick pick in Chromium, built as VS Code's Go to File and command palette are: a field that keeps the
keyboard and names the list item the arrows reach with aria-activedescendant. Each key that changes the
filter empties the list, so for some milliseconds the field itself has the focus, and then the new first
match takes it. NVDA on Windows, whose winEventLimiter keeps a thread's newest focus, reads only that
match; so does this, rather than the field, its list and then the match on every key.

LINDA_RIG_WM=marco nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_chromiumQuickPick.py
"""

import time

import chromiumSession
import webSession
from desktopSession import DesktopSession
from webSteps import STARTUP_BOUND, TIMED_SPEECH

PAGE = "quickPick.html"
#: The start of what the field says as it has the focus.
FIELD = "Search files by name combo box"
#: Seconds after a key in which anything more it brings would have been spoken.
QUIET = 1.5


def test_eachKeyReadsOnlyTheNewFirstMatch(tmp_path):
	webSession.requireBrowseLibraries()
	with DesktopSession(tmp_path / "desktop") as desktop:
		chromiumSession.clearAccessibilityStatus()
		nvda = desktop.startNVDA(webSession.BROWSE_CONFIG, env=TIMED_SPEECH)
		nvda.waitForLog("NVDA initialized", STARTUP_BOUND)
		chromiumSession.startChromium(desktop, PAGE)
		desktop.expect("heading level 1 Quick pick", since=0, timeout=STARTUP_BOUND)
		mark = desktop.mark()
		desktop.press("Tab")
		desktop.expect(f"{FIELD}…", "digits dot py 1 of 4", since=mark)
		time.sleep(QUIET)
		for keys, match in (
			("o", "other dot txt 1 of 3"),
			("t", "other dot txt 1 of 2"),
			("e", "notes dot md 1 of 1"),
		):
			mark = desktop.mark()
			desktop.typeText(keys)
			desktop.expect(match, since=mark)
			time.sleep(QUIET)
			assert desktop.spokenSince(mark) == [match], f"typing {keys!r}"
		mark = desktop.mark()
		desktop.press("BackSpace")
		desktop.expect("other dot txt 1 of 2", since=mark)
		time.sleep(QUIET)
		assert desktop.spokenSince(mark) == ["other dot txt 1 of 2"]
		# With nothing left to match, the field keeps the focus, and is read.
		mark = desktop.mark()
		desktop.typeText("z")
		desktop.expect(f"{FIELD}…", since=mark)
