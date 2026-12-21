"""Portable copies of LNVDA: the folder that Tools > Create portable copy and the release workflow make,
and the settings a portable copy starts with.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_portableCopy.py

The copy is made from a small tree that stands in for the Ubuntu package's files, since the dev
shell's Python is Nix's, which a portable copy cannot carry.
"""

import os
import subprocess
import sys
from pathlib import Path

import harness
import pytest

PORTABLE = harness.ROOT / "source" / "linuxPlatform" / "portableCopy.py"


def packageTree(root: Path) -> Path:
	"""The files of the Ubuntu package that a portable copy takes, with a little in each."""
	files = {
		"usr/lib/lnvda/bin/python3.12": "interpreter",
		"usr/lib/lnvda/lib/python3.12/os.py": "stdlib",
		"usr/lib/lnvda/lib/python3.12/__pycache__/os.cpython-312.pyc": "cache",
		"usr/lib/lnvda/python/wx/__init__.py": "wx",
		"usr/share/linda/linda.py": "entry",
		"usr/share/linda/linuxPlatform/__init__.py": "",
		"usr/lib/x86_64-linux-gnu/linda/libbre_vbuf.so": "engine",
		"usr/share/locale/ar/LC_MESSAGES/linda.mo": "arabic",
		"usr/share/locale/ar/LC_MESSAGES/gtk30.mo": "not ours",
		"usr/share/doc/linda/copyright": "licence",
	}
	for name, text in files.items():
		path = root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")
	return root


def tree(folder: Path) -> set[str]:
	return {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()}


def test_theReleaseWorkflowMakesACopyFromThePackagesFiles(tmp_path: Path):
	root = packageTree(tmp_path / "unpacked")
	folder = tmp_path / "out" / "lnvda"
	done = subprocess.run(
		[sys.executable, "-I", str(PORTABLE), str(root), str(folder)],
		capture_output=True,
		text=True,
		check=False,
	)
	assert done.returncode == 0, done.stderr
	assert done.stdout.strip() == str(folder / "lnvda")
	assert tree(folder) == {
		"lnvda",
		"python/bin/python3.12",
		"python/lib/python3.12/os.py",
		"modules/wx/__init__.py",
		"app/linda.py",
		"app/linuxPlatform/__init__.py",
		"lib/libbre_vbuf.so",
		"locale/ar/LC_MESSAGES/linda.mo",
		"doc/copyright",
	}
	assert (folder / "userConfig").is_dir()
	command = folder / "lnvda"
	assert os.access(command, os.X_OK)
	launcher = command.read_text(encoding="utf-8")
	assert 'exec "$here/python/bin/python3.12" -I -B "$here/app/linda.py" "$@"' in launcher
	assert 'export LINDA_PORTABLE="$here"' in launcher
	assert 'export LINDA_LIB_DIR="$here/lib"' in launcher


def test_aCopyGetsTheSettingsItIsGivenAndOnlyIntoAnEmptyFolder(tmp_path: Path):
	root = packageTree(tmp_path / "unpacked")
	settings = tmp_path / "settings"
	(settings / "addons" / "fasih").mkdir(parents=True)
	(settings / "nvda.ini").write_text("[general]\n", encoding="utf-8")
	(settings / "addons" / "fasih" / "manifest.ini").write_text("name = fasih\n", encoding="utf-8")
	busy = tmp_path / "busy"
	busy.mkdir()
	(busy / "something").write_text("", encoding="utf-8")
	done = harness.runChild(
		tmp_path,
		f"""
import pathlib
from linuxPlatform import portableCopy

sources = portableCopy.sourcesUnder(pathlib.Path({str(root)!r}))
portableCopy.create(sources, pathlib.Path({str(tmp_path / "copy")!r}), pathlib.Path({str(settings)!r}))
try:
	portableCopy.create(sources, pathlib.Path({str(busy)!r}))
except FileExistsError:
	refused = True
else:
	refused = False
result = refused
""",
	)
	done.assertClean()
	assert done.value is True
	assert (tmp_path / "copy" / "userConfig" / "nvda.ini").read_text(encoding="utf-8") == "[general]\n"
	assert (tmp_path / "copy" / "userConfig" / "addons" / "fasih" / "manifest.ini").is_file()
	assert sorted(p.name for p in busy.iterdir()) == ["something"]


@pytest.mark.parametrize(
	("arguments", "hasSettings", "expected"),
	[
		([], True, ["--config-path", "@C@"]),
		(["--debug-logging"], True, ["--config-path", "@C@", "--debug-logging"]),
		(["-c", "/elsewhere"], True, ["-c", "/elsewhere"]),
		(["--config-path=/elsewhere"], True, ["--config-path=/elsewhere"]),
		(["say", "Hello"], True, ["say", "--config-path", "@C@", "Hello"]),
		(["say", "Hello"], False, ["say", "--factory", "Hello"]),
		(["say", "--factory", "Hello"], True, ["say", "--factory", "Hello"]),
		(["--session-report"], True, ["--session-report"]),
	],
)
def test_aPortableCopyKeepsItsSettingsInItsFolder(
	tmp_path: Path, arguments: list[str], hasSettings: bool, expected: list[str]
):
	folder = tmp_path / "copy"
	(folder / "userConfig").mkdir(parents=True)
	if hasSettings:
		(folder / "userConfig" / "nvda.ini").write_text("", encoding="utf-8")
	done = harness.runChild(
		tmp_path,
		f"""
import pathlib
from linuxPlatform import portableCopy

result = portableCopy.withPortableConfig({arguments!r}, pathlib.Path({str(folder)!r}), ("--session-report",))
""",
	)
	done.assertClean()
	config = str(folder / "userConfig")
	assert done.value == [config if a == "@C@" else a for a in expected]
