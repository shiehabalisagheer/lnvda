"""The release's notes, which the release workflow takes from lnvda-changes.md by the release's title.

Run under the rig:
	nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_releaseNotes.py
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "release-notes.py"

CHANGES = """# What changes in each LNVDA release

Intro.

## LNVDA 2026.3.3 Beta 7

- **One:** the first line.
  It goes on.
- **Two:** the second. (#80)

## LNVDA 2026.3.3 Beta 6

- **Old:** an old line.

## LNVDA 2026.3.3 Beta 8

"""


def notes(tmp_path: Path, title: str, text: str = CHANGES) -> subprocess.CompletedProcess:
	changes = tmp_path / "lnvda-changes.md"
	changes.write_text(text, encoding="utf-8")
	return subprocess.run(
		[sys.executable, "-I", str(SCRIPT), title, str(changes)], capture_output=True, text=True, check=False
	)


def test_theReleasesSectionIsItsNotes(tmp_path: Path):
	done = notes(tmp_path, "LNVDA 2026.3.3 Beta 7")
	assert done.returncode == 0, done.stderr
	assert done.stdout == "- **One:** the first line.\n  It goes on.\n- **Two:** the second. (#80)\n"


def test_aReleaseWithNoSectionOrAnEmptyOneStops(tmp_path: Path):
	missing = notes(tmp_path, "LNVDA 2026.3.3 Beta 9")
	assert missing.returncode == 1 and "has no section headed '## LNVDA 2026.3.3 Beta 9'" in missing.stderr
	empty = notes(tmp_path, "LNVDA 2026.3.3 Beta 8")
	assert empty.returncode == 1 and "has nothing in it" in empty.stderr
	# A title that only begins another's is not that release.
	assert notes(tmp_path, "LNVDA 2026.3.3 Beta").returncode == 1


def test_theRepositorysFileHasTheNextReleasesSection(tmp_path: Path):
	"""Each change a user would notice adds its line to the section of the release it goes into."""
	done = subprocess.run(
		[sys.executable, "-I", str(SCRIPT), "LNVDA 2026.3.3 Beta 7", str(ROOT / "lnvda-changes.md")],
		capture_output=True,
		text=True,
		check=False,
	)
	assert done.returncode == 0, done.stderr
