"""LNVDA checks for updates as NVDA does, but asks GitHub for the newest release of its own
repository and takes the Ubuntu package made for this machine from it.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_updateCheck.py

Only the copy that the lnvda package installed checks: each test gives the child a dpkg database of
its own, through LINDA_DPKG_ADMINDIR, that does or does not list the child's updateCheck.py as the
package's. GitHub is a small HTTP server in the test process, on the rig's loopback, set as the
update mirror.
"""

import hashlib
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import harness
import pytest

INSTALLED = "2026.3.1+git20261201.aaaaaaa"
NEWER = "2026.3.1+git20261218.bbbbbbb"
PACKAGE = b"not really a package, but its bytes are what is checked"

#: Brings up NVDA's configuration as core.main does, then points the child at a dpkg database of the
#: test's own, in @ADMIN@, before updateCheck is imported.
STARTUP = """
import os
import config
from NVDAState import WritePaths

WritePaths.configDir = config.getUserDefaultConfigPath()
config.initConfigPath()
config.initialize()
os.environ["LINDA_DPKG_ADMINDIR"] = @ADMIN@
"""

#: Writes a dpkg database that lists the child's own updateCheck.py as the lnvda package's.
OWN_DATABASE = """
import importlib.util
import pathlib

admin = pathlib.Path(@ADMIN@)
(admin / "info").mkdir(parents=True, exist_ok=True)
own = os.path.realpath(importlib.util.find_spec("updateCheck").origin)
(admin / "info" / "lnvda.list").write_text("/usr\\n" + @LISTED@ + "\\n", encoding="utf-8")
(admin / "status").write_text(
	"Package: bash\\nStatus: install ok installed\\nVersion: 5.2\\n\\n"
	"Package: lnvda\\nStatus: @STATUS@\\nArchitecture: amd64\\nVersion: @VERSION@\\n",
	encoding="utf-8",
)
"""


def run(tmp_path: Path, body: str, **values: str) -> harness.ChildResult:
	code = STARTUP + body
	for name, value in {"ADMIN": str(tmp_path / "dpkg"), **values}.items():
		code = code.replace(f"@{name}@", repr(value))
	return harness.runChild(
		tmp_path,
		code,
		prepare="appDir",
		env={
			"XDG_CONFIG_HOME": str(tmp_path / "xdgConfig"),
			"XDG_CACHE_HOME": str(tmp_path / "xdgCache"),
			"XDG_STATE_HOME": str(tmp_path / "xdgState"),
		},
	)


def ownDatabase(listed: str = "own", status: str = "install ok installed", version: str = INSTALLED) -> str:
	return (
		OWN_DATABASE.replace("@LISTED@", "own" if listed == "own" else repr(listed))
		.replace("@STATUS@", status)
		.replace("@VERSION@", version)
	)


def test_versionsAreOrderedAsDpkgOrdersThem(tmp_path: Path):
	done = run(
		tmp_path,
		ownDatabase()
		+ """
import updateCheck

pairs = [
	(NEWER, INSTALLED),
	("2026.3.2", "2026.3.1+git20261218.bbbbbbb"),
	("1.0", "1.0~rc1"),
	("1:0.1", "2.0"),
	("1.0-2", "1.0-1"),
	("1.10", "1.9"),
	("1.0a", "1.0"),
	("1.0+b1", "1.0"),
]
result = {
	"newer": [updateCheck.compareVersions(a, b) > 0 for a, b in pairs],
	"older": [updateCheck.compareVersions(b, a) < 0 for a, b in pairs],
	"same": [updateCheck.compareVersions(a, a) for a, b in pairs] + [updateCheck.compareVersions("1.0", "1.00")],
}
""".replace("NEWER", repr(NEWER)).replace("INSTALLED", repr(INSTALLED)),
	)
	done.assertClean()
	assert done.value == {"newer": [True] * 8, "older": [True] * 8, "same": [0] * 9}


@pytest.mark.parametrize(
	("database", "supported"),
	[
		pytest.param("", False, id="no dpkg database"),
		pytest.param(ownDatabase(listed="/usr/share/linda/updateCheck.py"), False, id="another copy's"),
		pytest.param(ownDatabase(status="deinstall ok config-files"), False, id="removed package"),
		pytest.param(ownDatabase(), True, id="the package's own copy"),
	],
)
def test_onlyTheCopyThePackageInstalledChecks(tmp_path: Path, database: str, supported: bool):
	"""A copy run from source has no Check for update item or setting: git updates it."""
	done = run(
		tmp_path,
		database
		+ """
try:
	import updateCheck
except RuntimeError:
	result = None
else:
	result = updateCheck.installedVersion()
""",
	)
	done.assertClean()
	assert done.value == (INSTALLED if supported else None)


class GitHub:
	"""The newest release of LNVDA's repository, as GitHub's REST API gives it, and its packages."""

	def __init__(self) -> None:
		self.requests: list[tuple[str, str]] = []
		self.release: dict | None = None
		#: The newest releases, pre-releases included, newest first.
		self.listed: list[dict] = []
		self.package = PACKAGE
		github = self

		class Handler(BaseHTTPRequestHandler):
			def do_GET(self) -> None:
				github.requests.append((self.path, self.headers.get("User-Agent", "")))
				if self.path == "/releases/latest" and github.release is not None:
					data = json.dumps(github.release).encode()
				elif self.path.startswith("/releases?"):
					data = json.dumps(github.listed).encode()
				elif self.path == "/error":
					self.send_error(500)
					return
				elif self.path.startswith("/download/"):
					data = github.package
				else:
					self.send_error(404)
					return
				self.send_response(200)
				self.send_header("Content-Length", str(len(data)))
				self.end_headers()
				self.wfile.write(data)

			def log_message(self, format: str, *args) -> None:
				pass

		self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
		self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
		self._thread.start()

	def publish(self, version: str, digest: str | None = None) -> None:
		def asset(arch: str) -> dict:
			name = f"lnvda_{version}_{arch}.deb"
			return {
				"name": name,
				"size": len(PACKAGE),
				"digest": digest if digest is not None else f"sha256:{hashlib.sha256(PACKAGE).hexdigest()}",
				"browser_download_url": f"{self.url}/download/{name}",
			}

		self.release = {
			"tag_name": f"v{version}",
			"html_url": f"{self.url}/releases/tag/v{version}",
			"assets": [{"name": "lnvda-source.tar.gz", "size": 1}, asset("arm64"), asset("amd64")],
		}

	def close(self) -> None:
		self._server.shutdown()
		self._server.server_close()
		self._thread.join()


@pytest.fixture
def github() -> Iterator[GitHub]:
	server = GitHub()
	yield server
	server.close()


#: Asks the test's GitHub, as the update mirror, as checkForUpdate does in a check.
CHECK = """
import platform
import updateCheck

platform.machine = lambda: "x86_64"
config.conf["update"]["serverURL"] = @SERVER@ + "/releases/latest"
try:
	info = updateCheck.checkForUpdate()
except Exception as error:
	result = type(error).__name__
else:
	result = info and {key: getattr(info, key) for key in ("version", "pageUrl", "fileName", "size", "sha256")}
"""


def test_aNewerPackageForThisMachineIsOffered(tmp_path: Path, github: GitHub):
	github.publish(NEWER)
	done = run(tmp_path, ownDatabase() + CHECK, SERVER=github.url)
	done.assertClean()
	assert done.value == {
		"version": NEWER,
		"pageUrl": f"{github.url}/releases/tag/v{NEWER}",
		"fileName": f"lnvda_{NEWER}_amd64.deb",
		"size": len(PACKAGE),
		"sha256": hashlib.sha256(PACKAGE).hexdigest(),
	}
	assert github.requests == [("/releases/latest", "LNVDA update check")]


@pytest.mark.parametrize(
	("installed", "fileName", "offered"),
	[
		(INSTALLED, "lnvda_2026.3.3.deb", "2026.3.3"),
		("2026.3.3~beta5", "lnvda_2026.3.3.deb", "2026.3.3"),
		(INSTALLED, "lnvda_2026.3.3.Beta.5.deb", "2026.3.3~beta5"),
		("2026.3.3", "lnvda_2026.3.3.deb", None),
		("2026.3.3", "lnvda_2026.3.3.Beta.5.deb", None),
	],
)
def test_aReleasesPackageIsReadByTheNameTheReleaseGivesIt(
	tmp_path: Path, github: GitHub, installed: str, fileName: str, offered: str | None
):
	"""The release workflow names its package after the release, and builds it with the version that
	the name says."""
	github.publish(NEWER)
	github.release["assets"] = [
		{**asset, "name": fileName, "browser_download_url": f"{github.url}/download/{fileName}"}
		for asset in github.release["assets"]
		if asset["name"].endswith("_amd64.deb")
	]
	# a beta reads the newest releases, a stable release only the newest stable one
	github.listed = [github.release]
	done = run(tmp_path, ownDatabase(version=installed) + CHECK, SERVER=github.url)
	done.assertClean()
	assert (done.value and done.value["version"]) == offered
	if offered:
		assert done.value["fileName"] == fileName


@pytest.mark.parametrize("version", [INSTALLED, "2026.3.1+git20261130.ccccccc"])
def test_theSameOrAnOlderReleaseIsNoUpdate(tmp_path: Path, github: GitHub, version: str):
	github.publish(version)
	done = run(tmp_path, ownDatabase() + CHECK, SERVER=github.url)
	done.assertClean()
	assert done.value is None


def test_noStableReleaseYetIsNoUpdate(tmp_path: Path, github: GitHub):
	"""GitHub answers 404 for the newest release while the repository has none but betas, which it leaves
	out: there is nothing to offer yet, which the checker reports as no update, not as an error that
	Help > Check for update would show and every automatic check would log."""
	done = run(tmp_path, ownDatabase() + CHECK, SERVER=github.url)
	done.assertClean()
	assert done.value is None
	assert github.requests == [("/releases/latest", "LNVDA update check")]


@pytest.mark.parametrize(
	("installed", "listed", "offered"),
	[
		pytest.param("2026.3.3~beta5", ["2026.3.3.Beta.6", "2026.3.2"], "2026.3.3~beta6", id="newer beta"),
		pytest.param("2026.3.3~beta5", ["2026.3.3", "2026.3.3.Beta.6"], "2026.3.3", id="stable after it"),
		pytest.param("2026.3.3~beta5", ["2026.3.3.Beta.5", "2026.3.2"], None, id="the newest beta"),
		pytest.param("2026.3.3~beta5", [], None, id="no release"),
	],
)
def test_aBetaIsToldOfTheNextBeta(
	tmp_path: Path, github: GitHub, installed: str, listed: list[str], offered: str | None
):
	"""GitHub's newest release leaves out pre-releases, so a beta reads the newest releases with them."""
	for name in listed:
		fileName = f"lnvda_{name}.deb"
		github.listed.append(
			{
				"tag_name": f"v{name}",
				"html_url": f"{github.url}/releases/tag/v{name}",
				"prerelease": "Beta" in name,
				"assets": [
					{"name": f"{name}.portable.tar.gz", "size": 1},
					{
						"name": fileName,
						"size": 1,
						"browser_download_url": f"{github.url}/download/{fileName}",
					},
				],
			}
		)
	github.listed.append({"draft": True, "assets": [{"name": "lnvda_2027.1.deb", "size": 1}]})
	done = run(tmp_path, ownDatabase(version=installed) + CHECK, SERVER=github.url)
	done.assertClean()
	assert (done.value and done.value["version"]) == offered
	assert github.requests == [("/releases?per_page=20", "LNVDA update check")]


def test_anotherFailureIsStillAnError(tmp_path: Path, github: GitHub):
	"""A server error is still an error, which an automatic check only tries again later."""
	github.publish(NEWER)
	done = run(tmp_path, ownDatabase() + CHECK.replace('"/releases/latest"', '"/error"'), SERVER=github.url)
	done.assertClean()
	assert done.value == "HTTPError"


#: Downloads the update that the test's GitHub offers into @DEST@, as the download dialog does, without
#: the dialog.
DOWNLOAD = """
import pathlib
import platform
import updateCheck

platform.machine = lambda: "x86_64"
updateCheck.wx.CallAfter = lambda *args, **kwargs: None
config.conf["update"]["serverURL"] = @SERVER@ + "/releases/latest"
info = updateCheck.checkForUpdate()
downloader = updateCheck.UpdateDownloader(info)
downloader.destPath = pathlib.Path(@DEST@) / info.fileName
try:
	downloader._download()
except OSError as error:
	result = str(error)
else:
	result = "downloaded"
"""


@pytest.mark.parametrize(
	("digest", "package", "outcome"),
	[
		pytest.param(None, PACKAGE, "downloaded", id="as listed"),
		pytest.param("", PACKAGE, "downloaded", id="no digest listed"),
		pytest.param(
			None, PACKAGE[:-1] + b"!", "the downloaded package is not the one GitHub lists", id="altered"
		),
		pytest.param(
			None, PACKAGE[:10], "the downloaded package is not the one GitHub lists", id="cut short"
		),
	],
)
def test_aDownloadIsKeptOnlyIfItIsWhatGitHubLists(
	tmp_path: Path,
	github: GitHub,
	digest: str | None,
	package: bytes,
	outcome: str,
):
	github.publish(NEWER, digest=digest)
	github.package = package
	dest = tmp_path / "Downloads"
	dest.mkdir()
	done = run(tmp_path, ownDatabase() + DOWNLOAD.replace("@DEST@", repr(str(dest))), SERVER=github.url)
	done.assertClean()
	assert done.value == outcome
	kept = sorted(path.name for path in dest.iterdir())
	assert kept == ([f"lnvda_{NEWER}_amd64.deb"] if outcome == "downloaded" else [])
	if kept:
		assert (dest / kept[0]).read_bytes() == PACKAGE


def test_theInstallAsksForTheAdministratorThroughPolkit(tmp_path: Path):
	done = run(
		tmp_path,
		ownDatabase()
		+ """
import pathlib
import shutil
import updateCheck

found = {"pkexec": "/usr/bin/pkexec", "apt-get": "/usr/bin/apt-get"}
shutil.which = found.get
package = pathlib.Path("/home/someone/Downloads/lnvda_1_amd64.deb")
withPolkit = updateCheck.installCommand(package)
found.pop("pkexec")
result = [withPolkit, updateCheck.installCommand(package)]
""",
	)
	done.assertClean()
	assert done.value == [
		["/usr/bin/pkexec", "/usr/bin/apt-get", "install", "-y", "/home/someone/Downloads/lnvda_1_amd64.deb"],
		None,
	]


def test_whenTheLastCheckWasIsKeptBetweenRuns(tmp_path: Path):
	done = run(
		tmp_path,
		ownDatabase()
		+ """
import updateCheck

updateCheck.loadState()
first = dict(updateCheck.state)
updateCheck.state["lastCheck"] = 1234.5
updateCheck.state["dontRemindVersion"] = "2"
updateCheck.saveState()
updateCheck.state = {}
updateCheck.loadState()
result = [first, updateCheck.state, os.path.relpath(updateCheck._stateFile(), @XDG@)]
""".replace("@XDG@", repr(str(tmp_path / "xdgCache"))),
	)
	done.assertClean()
	assert done.value == [
		{"lastCheck": 0, "dontRemindVersion": None},
		{"lastCheck": 1234.5, "dontRemindVersion": "2"},
		"linda/updateCheckState.json",
	]
