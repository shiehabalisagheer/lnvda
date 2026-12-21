"""Install LNVDA, in the Tools menu of a copy that the package did not install: the newest release's
Ubuntu package, downloaded from GitHub and installed through apt with polkit.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_packageInstall.py

Each test gives the child a dpkg database of its own, through LINDA_DPKG_ADMINDIR. GitHub is a small
HTTP server in the test process, on the rig's loopback.
"""

import hashlib
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import harness
import pytest

PACKAGE = b"not really a package, but its bytes are what is checked"

#: A dpkg database in @ADMIN@ whose lnvda package lists @LISTED@, or the child's own packageInstall.py.
DATABASE = """
import importlib.util
import os
import pathlib

admin = pathlib.Path(@ADMIN@)
(admin / "info").mkdir(parents=True, exist_ok=True)
own = os.path.realpath(importlib.util.find_spec("linuxPlatform.packageInstall").origin)
listed = own if @LISTED@ == "own" else @LISTED@
(admin / "info" / "lnvda.list").write_text("/usr\\n" + listed + "\\n", encoding="utf-8")
(admin / "status").write_text("Package: lnvda\\nStatus: install ok installed\\nVersion: 1\\n", encoding="utf-8")
os.environ["LINDA_DPKG_ADMINDIR"] = str(admin)
"""


def run(tmp_path: Path, body: str, listed: str = "/usr/share/linda/other.py") -> harness.ChildResult:
	code = DATABASE.replace("@ADMIN@", repr(str(tmp_path / "dpkg"))).replace("@LISTED@", repr(listed))
	return harness.runChild(tmp_path, code + body)


def asset(name: str, url: str = "http://example.invalid") -> dict:
	return {
		"name": name,
		"size": len(PACKAGE),
		"digest": f"sha256:{hashlib.sha256(PACKAGE).hexdigest()}",
		"browser_download_url": f"{url}/download/{name}",
	}


def test_theNewestReleaseWithAPackageIsChosen(tmp_path: Path):
	releases = [
		{"name": "A draft", "draft": True, "assets": [asset("lnvda_9.deb")]},
		{"name": "No package", "prerelease": True, "assets": [asset("lnvda-source.tar.gz")]},
		{
			"name": "LNVDA 2026.3.1 Beta 5",
			"prerelease": True,
			"assets": [asset("lnvda_2026.3.1.Beta.5_arm64.deb"), asset("lnvda_2026.3.1.Beta.5.deb")],
		},
		{"name": "LNVDA 2026.3.1", "prerelease": False, "assets": [asset("lnvda_2026.3.1.deb")]},
	]
	done = run(
		tmp_path,
		f"""
from linuxPlatform import packageInstall

releases = {releases!r}
chosen = packageInstall.newestRelease(releases)
stable = packageInstall.newestRelease(releases[3:])
dpkgNamed = packageInstall.newestRelease([{{"name": "R", "assets": {[asset("lnvda_1+git1.a_arm64.deb"), asset("lnvda_1+git1.a_amd64.deb")]!r}}}])
result = [
	(chosen.name, chosen.isBeta, chosen.fileName),
	(stable.name, stable.isBeta, stable.fileName),
	dpkgNamed.fileName,
	packageInstall.newestRelease(releases[:2]),
]
""",
	)
	done.assertClean()
	assert done.value == [
		["LNVDA 2026.3.1 Beta 5", True, "lnvda_2026.3.1.Beta.5.deb"],
		["LNVDA 2026.3.1", False, "lnvda_2026.3.1.deb"],
		"lnvda_1+git1.a_amd64.deb",
		None,
	]


@pytest.mark.parametrize(
	("listed", "secure", "machine", "offered"),
	[
		("/usr/share/linda/other.py", False, "x86_64", True),
		("own", False, "x86_64", False),
		("/usr/share/linda/other.py", True, "x86_64", False),
		("/usr/share/linda/other.py", False, "aarch64", False),
	],
)
def test_itIsOfferedOnlyWhereItCanInstall(
	tmp_path: Path, listed: str, secure: bool, machine: str, offered: bool
):
	done = run(
		tmp_path,
		f"""
import platform
import shutil
import globalVars
from linuxPlatform import packageInstall

platform.machine = lambda: {machine!r}
shutil.which = {{"apt-get": "/usr/bin/apt-get"}}.get
globalVars.appArgs.secure = {secure!r}
result = packageInstall.isOffered()
""",
		listed=listed,
	)
	done.assertClean()
	assert done.value is offered


def test_theInstallAsksForTheAdministratorThroughPolkit(tmp_path: Path):
	done = run(
		tmp_path,
		"""
import pathlib
import shutil
from linuxPlatform import packageInstall

found = {"pkexec": "/usr/bin/pkexec", "apt-get": "/usr/bin/apt-get"}
shutil.which = found.get
package = pathlib.Path("/home/someone/Downloads/lnvda_2026.3.3.deb")
withPolkit = packageInstall.installCommand(package)
found.pop("pkexec")
result = [withPolkit, packageInstall.installCommand(package)]
""",
	)
	done.assertClean()
	assert done.value == [
		[
			"/usr/bin/pkexec",
			"/usr/bin/apt-get",
			"install",
			"-y",
			"/home/someone/Downloads/lnvda_2026.3.3.deb",
		],
		None,
	]


class GitHub:
	def __init__(self) -> None:
		self.package = PACKAGE
		github = self

		class Handler(BaseHTTPRequestHandler):
			def do_GET(self) -> None:
				if not self.path.startswith("/download/"):
					self.send_error(404)
					return
				self.send_response(200)
				self.send_header("Content-Length", str(len(github.package)))
				self.end_headers()
				self.wfile.write(github.package)

			def log_message(self, format: str, *args) -> None:
				pass

		self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
		self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
		self._thread.start()

	def close(self) -> None:
		self._server.shutdown()
		self._server.server_close()
		self._thread.join()


@pytest.fixture
def github() -> Iterator[GitHub]:
	server = GitHub()
	yield server
	server.close()


@pytest.mark.parametrize(
	("package", "kept"),
	[(PACKAGE, True), (b"something else entirely, of another length", False)],
)
def test_aDownloadIsKeptOnlyIfItIsWhatGitHubLists(tmp_path: Path, github: GitHub, package: bytes, kept: bool):
	github.package = package
	dest = tmp_path / "Downloads"
	dest.mkdir()
	done = run(
		tmp_path,
		f"""
import pathlib
from linuxPlatform import packageInstall

release = packageInstall.newestRelease([{{"name": "R", "assets": [{asset("lnvda_2026.3.3.deb", github.url)!r}]}}])
try:
	result = str(packageInstall.download(release, pathlib.Path({str(dest)!r})))
except OSError as error:
	result = "refused"
""",
	)
	done.assertClean()
	assert done.value == (str(dest / "lnvda_2026.3.3.deb") if kept else "refused")
	assert sorted(path.name for path in dest.iterdir()) == (["lnvda_2026.3.3.deb"] if kept else [])
