"""The Ubuntu package's maintainer scripts, run as dpkg runs them, under DPKG_ROOT so that what they do
lands in a directory of the test's own."""

import subprocess
from pathlib import Path

import harness

SCRIPTS = Path(harness.ROOT) / "packaging" / "deb"
FLAG = "etc/linda-gdm-enabled"


def _run(script: str, root: Path, *arguments: str) -> None:
	subprocess.run(
		["sh", "-e", str(SCRIPTS / script), *arguments],
		env={"PATH": "/usr/bin:/bin", "DPKG_ROOT": str(root)},
		check=True,
		timeout=30,
	)


def test_purgeRemovesTheLoginScreenFlagAndOnlyAPurgeDoes(tmp_path: Path):
	"""The flag an administrator sets in LNVDA's settings, which dpkg does not know of, stays through a
	removal and an upgrade, as the administrator's choice does, and goes with a purge, so that
	installing the package again starts no screen reader at the login screen."""
	flag = tmp_path / FLAG
	flag.parent.mkdir(parents=True)
	flag.touch()
	_run("postrm", tmp_path, "upgrade", "2026.3.1")
	assert flag.exists()
	_run("postrm", tmp_path, "purge")
	assert not flag.exists()
	# A purge of a package whose flag was never set is not an error.
	_run("postrm", tmp_path, "purge")
