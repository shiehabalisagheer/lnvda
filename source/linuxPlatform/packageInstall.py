# A part of LNVDA
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Installing LNVDA's Ubuntu package from a copy that is not installed, as NVDA's Install NVDA does.

NVDA's installer copies the running NVDA into Program Files. On Linux the Ubuntu package is the
installer: this downloads the package of LNVDA's newest release on GitHub, a beta included while no
stable release is newer, installs it through apt, with the administrator password asked by polkit,
and then starts the installed copy, which takes the place of this one.

It is offered where apt can install the package, by a copy that the package did not install: a
portable copy, or one run from Nix or from a source checkout.
"""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import globalVars
from logHandler import log

#: LNVDA's releases, newest first, in GitHub's REST API.
RELEASES_URL = "https://api.github.com/repos/shiehabalisagheer/lnvda/releases?per_page=20"
#: The package that LNVDA is installed as.
PACKAGE = "lnvda"
#: dpkg's database, which updateCheck reads too.
ADMINDIR_VARIABLE = "LINDA_DPKG_ADMINDIR"
#: The command the package installs.
INSTALLED_COMMAND = "/usr/bin/lnvda"
#: How long to wait for GitHub, in seconds.
TIMEOUT = 30
#: The package's file name in a release: lnvda_2026.3.3.deb, lnvda_2026.3.1.Beta.4.deb, or as dpkg
#: names it, lnvda_VERSION_ARCH.deb.
_PACKAGE_FILE = re.compile(r"^lnvda_[^/]+\.deb$")
#: The architecture that the Ubuntu package is built for.
PACKAGE_ARCHITECTURE = "amd64"


@dataclass(frozen=True)
class Release:
	name: str
	isBeta: bool
	fileName: str
	downloadUrl: str
	size: int
	#: The SHA-256 digest that GitHub gives the file, if it gives one.
	sha256: str | None


def _adminDir() -> Path:
	return Path(os.environ.get(ADMINDIR_VARIABLE) or "/var/lib/dpkg")


def isInstalledByPackage() -> bool:
	"""Whether this running copy is the one that the lnvda package installed."""
	try:
		files = (_adminDir() / "info" / f"{PACKAGE}.list").read_text(encoding="utf-8").splitlines()
	except OSError:
		return False
	return os.path.realpath(__file__) in files or os.path.abspath(__file__) in files


def isOffered() -> bool:
	"""Whether the Tools menu offers to install the package."""
	if globalVars.appArgs.secure or isInstalledByPackage():
		return False
	machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
	return (
		machine == PACKAGE_ARCHITECTURE
		and (_adminDir() / "status").is_file()
		and shutil.which("apt-get") is not None
	)


def newestRelease(releases: list[dict]) -> Release | None:
	"""The newest release, of GitHub's list, that holds the package and is not a draft."""
	for release in releases:
		if release.get("draft"):
			continue
		for asset in release.get("assets", ()):
			name = asset.get("name", "")
			if not _PACKAGE_FILE.match(name) or not (
				name.endswith(f"_{PACKAGE_ARCHITECTURE}.deb") or name.count("_") == 1
			):
				continue
			digest = asset.get("digest") or ""
			return Release(
				name=release.get("name") or release.get("tag_name", ""),
				isBeta=bool(release.get("prerelease")),
				fileName=name,
				downloadUrl=asset["browser_download_url"],
				size=int(asset.get("size") or 0),
				sha256=digest.removeprefix("sha256:") if digest.startswith("sha256:") else None,
			)
	return None


def fetchNewestRelease() -> Release | None:
	"""Asks GitHub for LNVDA's releases.

	@raise OSError: or another exception if GitHub could not be reached or answered something else.
	"""
	import requests

	response = requests.get(
		RELEASES_URL,
		headers={"Accept": "application/vnd.github+json", "User-Agent": "LNVDA installer"},
		timeout=TIMEOUT,
	)
	response.raise_for_status()
	return newestRelease(response.json())


def download(release: Release, directory: Path, shouldCancel=lambda: False, progress=None) -> Path | None:
	"""Downloads the release's package into directory, checking it against what GitHub lists.

	@return: The package, or None if cancelled.
	@raise OSError: or another exception if the download failed or is not what GitHub lists.
	"""
	import requests

	destination = directory / release.fileName
	partial = destination.with_name(f".{destination.name}.part")
	digest = hashlib.sha256()
	received = 0
	with requests.get(
		release.downloadUrl,
		headers={"User-Agent": "LNVDA installer"},
		stream=True,
		timeout=TIMEOUT,
	) as response:
		response.raise_for_status()
		total = release.size or int(response.headers.get("Content-Length") or 0)
		with open(partial, "wb") as f:
			for chunk in response.iter_content(65536):
				if shouldCancel():
					break
				f.write(chunk)
				digest.update(chunk)
				received += len(chunk)
				if progress is not None:
					progress(received, total)
	if shouldCancel():
		partial.unlink(missing_ok=True)
		return None
	if (release.size and received != release.size) or (
		release.sha256 and digest.hexdigest() != release.sha256
	):
		partial.unlink(missing_ok=True)
		raise OSError("the downloaded package is not the one GitHub lists")
	os.replace(partial, destination)
	return destination


def downloadDir() -> Path:
	"""The user's Downloads directory, or their home where they have none."""
	try:
		from gi.repository import GLib

		found = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
	except (ImportError, ValueError, AttributeError):
		found = None
	return Path(found) if found and os.path.isdir(found) else Path.home()


def installCommand(package: Path) -> list[str] | None:
	"""The command that installs the package as administrator, or None where polkit's pkexec is missing."""
	pkexec = shutil.which("pkexec")
	aptGet = shutil.which("apt-get") or "/usr/bin/apt-get"
	if pkexec is None:
		return None
	return [pkexec, aptGet, "install", "-y", str(package.resolve())]


def install(package: Path) -> bool:
	"""Installs the package, asking for the administrator password through polkit."""
	command = installCommand(package)
	if command is None:
		return False
	try:
		done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
	except OSError:
		log.exception("Could not run the package's installation")
		return False
	if done.returncode != 0:
		log.error(f"Installing LNVDA's package failed ({done.returncode}): {done.stderr.strip()}")
		return False
	return True


def startInstalledCopy() -> None:
	"""Starts the copy the package installed, which replaces this one as any new copy does."""
	subprocess.Popen(
		[INSTALLED_COMMAND],
		stdin=subprocess.DEVNULL,
		stdout=subprocess.DEVNULL,
		stderr=subprocess.DEVNULL,
		start_new_session=True,
	)


def showInstallGui() -> None:
	"""Asks GitHub for the newest release, offers to install it, then installs it."""
	import gui
	import wx

	def failed(message: str) -> None:
		# Translators: The title of an error message dialog.
		gui.messageBox(message, _("Error"), wx.OK | wx.ICON_ERROR)

	def offer(release: Release | None) -> None:
		if release is None:
			# Translators: Shown when GitHub lists no release of LNVDA with a package to install.
			failed(_("No release of LNVDA with a package to install was found."))
			return
		message = (
			_(
				# Translators: Asks whether to install LNVDA's package. {name} is the release's name,
				# such as LNVDA 2026.3.3.
				"{name}, a test version, will be downloaded from GitHub and installed for everyone on this "
				"computer. Installing asks for the administrator password, and the installed LNVDA then "
				"starts in place of this copy. Install it?",
			)
			if release.isBeta
			else _(
				# Translators: Asks whether to install LNVDA's package. {name} is the release's name,
				# such as LNVDA 2026.3.3.
				"{name} will be downloaded from GitHub and installed for everyone on this computer. "
				"Installing asks for the administrator password, and the installed LNVDA then starts in "
				"place of this copy. Install it?",
			)
		).format(name=release.name)
		# Translators: The title of the dialog that installs LNVDA.
		if gui.messageBox(message, _("Install LNVDA"), wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
			return
		progress = gui.IndeterminateProgressDialog(
			gui.mainFrame,
			# Translators: The title of the dialog displayed while LNVDA is installed.
			_("Installing LNVDA"),
			# Translators: The progress message displayed while LNVDA is downloaded and installed.
			_("Downloading and installing LNVDA"),
		)

		def work() -> None:
			try:
				package = download(release, downloadDir())
				ok = package is not None and install(package)
			except Exception:  # noqa: BLE001 - whatever stops it is reported as a failed installation.
				log.debugWarning("Could not download LNVDA's package", exc_info=True)
				package, ok = None, False
			wx.CallAfter(finish, package, ok)

		def finish(package: Path | None, ok: bool) -> None:
			progress.done()
			if ok:
				startInstalledCopy()
				return
			if package is None:
				# Translators: Shown when LNVDA's package could not be downloaded.
				failed(_("LNVDA's package could not be downloaded."))
				return
			failed(
				_(
					# Translators: Shown when LNVDA could not install its package for the user.
					# {command} is the command that installs it from a terminal.
					"LNVDA could not install its package. You can install it from a terminal with:\n{command}",
				).format(command=f"sudo apt install {package.resolve()}"),
			)

		threading.Thread(target=work, name="LNVDA installation", daemon=True).start()

	def look() -> None:
		try:
			release = fetchNewestRelease()
		except Exception:  # noqa: BLE001 - whatever stops it is reported as GitHub not answering.
			log.debugWarning("Could not ask GitHub for LNVDA's releases", exc_info=True)
			# Translators: Shown when GitHub could not be asked for LNVDA's releases.
			wx.CallAfter(failed, _("GitHub could not be reached to find LNVDA's newest release."))
			return
		wx.CallAfter(offer, release)

	threading.Thread(target=look, name="LNVDA installation check", daemon=True).start()
