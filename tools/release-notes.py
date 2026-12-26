"""Print the section of lnvda-changes.md whose heading is a release's title, for the release's page.

	python3 -I tools/release-notes.py "LNVDA 2026.3.3 Beta 7" lnvda-changes.md

Exits with 1, saying why, if the file has no such section or the section has nothing in it, so that a
release is not published without its notes.
"""

import sys
from pathlib import Path


def section(text: str, title: str) -> str | None:
	"""The lines under the level-two heading that is title, up to the next level-two heading, stripped;
	None if there is no such heading."""
	lines = text.splitlines()
	heading = f"## {title}"
	try:
		start = next(i for i, line in enumerate(lines) if line.rstrip() == heading)
	except StopIteration:
		return None
	end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
	return "\n".join(lines[start + 1 : end]).strip()


def main(argv: list[str]) -> int:
	if len(argv) != 3:
		print(__doc__, file=sys.stderr)
		return 2
	title, path = argv[1], Path(argv[2])
	found = section(path.read_text(encoding="utf-8"), title)
	if found is None:
		print(f"{path} has no section headed '## {title}'.", file=sys.stderr)
		return 1
	if not found:
		print(f"The section '## {title}' in {path} has nothing in it.", file=sys.stderr)
		return 1
	print(found)
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv))
