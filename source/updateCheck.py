# A part of LNVDA
# Copyright (C) 2012-2025 NV Access Limited, Zahari Yurukov, Babbage B.V., Joseph Lee
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Checking for, downloading and installing updates to LNVDA.

As NVDA does, LNVDA checks once a day, and on request from the Help menu, and offers to download and
install a newer version. NVDA asks NV Access's server; LNVDA asks GitHub for the newest release of
its own repository, and takes from it the Ubuntu package for this machine. The package installs
through apt, with the administrator password asked by polkit, and LNVDA then restarts.

Only the copy that the lnvda package installed checks for updates: a copy run from source is
updated with git.

@note: This module raises C{RuntimeError} on import if update checking is not supported here.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import globalVars

if globalVars.appArgs.secure:
	raise RuntimeError("updates disabled in secure mode")

import config
import core
import gui
import NVDAState
import wx
from gui import guiHelper
from gui.dpiScalingHelper import DpiScalingHelperMixinWithoutInit
from logHandler import log

#: The newest release of LNVDA's repository, in GitHub's REST API.
RELEASES_URL = "https://api.github.com/repos/shiehabalisagheer/lnvda/releases/latest"
#: The package that LNVDA is installed as.
PACKAGE = "lnvda"
#: dpkg's database, where dpkg records what is installed and which files each package holds.
ADMINDIR_VARIABLE = "LINDA_DPKG_ADMINDIR"
#: How long between automatic checks, in seconds.
CHECK_INTERVAL = 86400  # 1 day
#: How long until a failed automatic check is tried again, in seconds.
RETRY_INTERVAL = 600  # 10 min
#: How long to wait for GitHub, in seconds.
TIMEOUT = 30
STATE_FILE = "updateCheckState.json"


def _adminDir() -> Path:
	return Path(os.environ.get(ADMINDIR_VARIABLE) or "/var/lib/dpkg")


def installedVersion() -> str | None:
	"""The version of the lnvda package, if this running copy is the one that the package installed."""
	adminDir = _adminDir()
	try:
		files = (adminDir / "info" / f"{PACKAGE}.list").read_text(encoding="utf-8").splitlines()
	except OSError:
		return None
	if os.path.realpath(__file__) not in files and os.path.abspath(__file__) not in files:
		return None
	try:
		status = (adminDir / "status").read_text(encoding="utf-8")
	except OSError:
		return None
	for stanza in status.split("\n\n"):
		fields = dict(re.findall(r"^([A-Za-z-]+): ?(.*)$", stanza, re.MULTILINE))
		if fields.get("Package") == PACKAGE and fields.get("Status", "").endswith(" installed"):
			return fields.get("Version")
	return None


def packageArchitecture() -> str:
	"""This machine's architecture, as Debian names it in a package's file name."""
	machine = platform.machine()
	return {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "armhf", "i686": "i386"}.get(machine, machine)


# Debian's version ordering, as dpkg --compare-versions has it.


def _order(c: str) -> int:
	if c.isdigit():
		return 0
	if c.isalpha():
		return ord(c)
	if c == "~":
		return -1
	return ord(c) + 256


def _compareParts(a: str, b: str) -> int:
	i = j = 0
	while i < len(a) or j < len(b):
		while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
			ac = _order(a[i]) if i < len(a) else 0
			bc = _order(b[j]) if j < len(b) else 0
			if ac != bc:
				return ac - bc
			i += 1
			j += 1
		while i < len(a) and a[i] == "0":
			i += 1
		while j < len(b) and b[j] == "0":
			j += 1
		firstDifference = 0
		while i < len(a) and a[i].isdigit() and j < len(b) and b[j].isdigit():
			if not firstDifference:
				firstDifference = ord(a[i]) - ord(b[j])
			i += 1
			j += 1
		if i < len(a) and a[i].isdigit():
			return 1
		if j < len(b) and b[j].isdigit():
			return -1
		if firstDifference:
			return firstDifference
	return 0


def _split(version: str) -> tuple[int, str, str]:
	epoch, _, rest = version.rpartition(":") if ":" in version else ("0", "", version)
	upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "")
	return int(epoch or 0), upstream, revision


def compareVersions(a: str, b: str) -> int:
	"""Less than 0 if a is older than b, 0 if they are the same version, more than 0 if a is newer."""
	ea, ua, ra = _split(a)
	eb, ub, rb = _split(b)
	if ea != eb:
		return ea - eb
	return _compareParts(ua, ub) or _compareParts(ra, rb)


@dataclass
class UpdateInfo:
	version: str
	#: The release's page on GitHub.
	pageUrl: str
	fileName: str
	downloadUrl: str
	size: int
	#: The SHA-256 digest that GitHub gives the file, if it gives one.
	sha256: str | None


_PACKAGE_FILE = re.compile(r"^lnvda_(?P<version>[^_/]+)_(?P<arch>[^_/]+)\.deb$")
#: A release's package, as the release workflow names it after the release: lnvda_2026.3.3.deb, or
#: lnvda_2026.3.3.Beta.5.deb for a beta, whose package version is 2026.3.3~beta5. Only amd64 has one.
_RELEASE_FILE = re.compile(r"^lnvda_(?P<base>\d+(?:\.\d+)*)(?:\.Beta\.(?P<beta>\d+))?\.deb$")
_RELEASE_ARCH = "amd64"


def packageVersion(fileName: str) -> str | None:
	"""The package version that a release's package file name says, for this machine, or None."""
	if match := _PACKAGE_FILE.match(fileName):
		return match["version"] if match["arch"] == packageArchitecture() else None
	if (match := _RELEASE_FILE.match(fileName)) and packageArchitecture() == _RELEASE_ARCH:
		return match["base"] + (f"~beta{match['beta']}" if match["beta"] else "")
	return None


def _releasesUrl() -> str:
	return config.conf["update"]["serverURL"] or RELEASES_URL


#: How many of the newest releases a beta's check reads, which holds the newest beta and stable release.
RELEASES_LISTED = 20


def _get(url: str):
	import requests

	return requests.get(
		url,
		headers={"Accept": "application/vnd.github+json", "User-Agent": "LNVDA update check"},
		timeout=TIMEOUT,
	)


def _releases(current: str) -> list[dict]:
	"""The releases that may hold an update for the installed version.
	GitHub's newest release leaves out pre-releases, so a beta's user would never hear of the next beta:
	a beta reads the newest releases, pre-releases included, and a stable release reads the newest
	stable one only.
	"""
	url = _releasesUrl()
	if "~beta" in current and url.endswith("/latest"):
		response = _get(f"{url.removesuffix('/latest')}?per_page={RELEASES_LISTED}")
		response.raise_for_status()
		return [release for release in response.json() if not release.get("draft")]
	response = _get(url)
	if response.status_code == 404:
		# GitHub has no newest release while every release is a pre-release: nothing to offer yet, which
		# is no update rather than an error.
		return []
	response.raise_for_status()
	return [response.json()]


def checkForUpdate(auto: bool = False) -> UpdateInfo | None:
	"""Asks GitHub whether its newest release holds a newer package for this machine.
	@raise RuntimeError: if this copy is not the one the package installed.
	@raise OSError: or another exception if GitHub could not be reached or answered something else.
	"""
	current = installedVersion()
	if current is None:
		raise RuntimeError("this copy of LNVDA was not installed by its package")
	best: UpdateInfo | None = None
	for release in _releases(current):
		for asset in release.get("assets", ()):
			version = packageVersion(asset.get("name", ""))
			if version is None:
				continue
			if compareVersions(version, current) <= 0 or (
				best and compareVersions(version, best.version) <= 0
			):
				break
			digest = asset.get("digest") or ""
			best = UpdateInfo(
				version=version,
				pageUrl=release.get("html_url", ""),
				fileName=asset["name"],
				downloadUrl=asset["browser_download_url"],
				size=int(asset.get("size") or 0),
				sha256=digest.removeprefix("sha256:") if digest.startswith("sha256:") else None,
			)
			break
	return best


# The state kept between runs: when the last check was, and the version not to remind of again.

state: dict = {}


def _stateFile() -> str:
	from linuxPlatform import xdg

	return os.path.join(xdg.cacheDirFor(NVDAState.WritePaths.configDir), STATE_FILE)


def loadState() -> None:
	global state
	state = {"lastCheck": 0, "dontRemindVersion": None}
	try:
		with open(_stateFile(), encoding="utf-8") as f:
			kept = json.load(f)
		if isinstance(kept, dict):
			state.update(
				{key: kept[key] for key in ("lastCheck", "dontRemindVersion") if key in kept},
			)
	except FileNotFoundError:
		pass
	except (OSError, ValueError):
		log.debugWarning("Ignoring an unreadable update check state", exc_info=True)
	if not isinstance(state["lastCheck"], (int, float)):
		state["lastCheck"] = 0


def saveState() -> None:
	path = _stateFile()
	try:
		os.makedirs(os.path.dirname(path), exist_ok=True)
		temporary = f"{path}.{os.getpid()}"
		with open(temporary, "w", encoding="utf-8") as f:
			json.dump(state, f)
		os.replace(temporary, path)
	except OSError:
		log.debugWarning("Could not keep the update check state", exc_info=True)


# Checking, by hand and automatically.


class UpdateChecker:
	"""Check for an updated version of LNVDA, without blocking.
	To use, call L{check} on an instance.
	"""

	AUTO = False

	def check(self):
		"""Check for an update."""
		t = threading.Thread(name=f"{self.__class__.__module__}.{self.check.__qualname__}", target=self._bg)
		t.daemon = True
		self._started()
		t.start()

	def _bg(self):
		try:
			info = checkForUpdate(self.AUTO)
		except Exception:  # noqa: BLE001 - whatever stops a check is reported to the user as a failed check.
			log.debugWarning("Error checking for update", exc_info=True)
			self._error()
			return
		self._result(info)
		if info:
			state["dontRemindVersion"] = info.version
		state["lastCheck"] = time.time()
		saveState()
		if autoChecker:
			autoChecker.setNextCheck()

	def _started(self):
		self._progressDialog = gui.IndeterminateProgressDialog(
			gui.mainFrame,
			# Translators: The title of the dialog displayed while manually checking for an NVDA update.
			_("Checking for Update"),
			# Translators: The progress message displayed while manually checking for an NVDA update.
			_("Checking for update"),
		)

	def _error(self):
		if url := config.conf["update"]["serverURL"]:
			tip = pgettext(
				"updateCheck",
				# Translators: A suggestion of what to do when checking for NVDA updates fails and an update mirror is being used.
				# {url} will be replaced with the mirror URL.
				"Make sure you are connected to the internet, and the NVDA update mirror URL is valid.\n"
				"Mirror URL: {url}",
			).format(url=url)
		else:
			# Translators: Presented when checking for LNVDA updates fails because GitHub could not be reached.
			tip = _("Make sure you are connected to the internet. Updates come from LNVDA's page on GitHub.")
		message = pgettext(
			"updateCheck",
			# Translators: A message indicating that an error occurred while checking for an update to NVDA.
			# tip will be replaced with a context sensitive suggestion of next steps.
			"Error checking for update.\n{tip}",
		).format(tip=tip)
		wx.CallAfter(self._progressDialog.done)
		self._progressDialog = None
		wx.CallAfter(
			gui.messageBox,
			message,
			# Translators: The title of an error message dialog.
			_("Error"),
			wx.OK | wx.ICON_ERROR,
		)

	def _result(self, info: UpdateInfo | None) -> None:
		wx.CallAfter(self._progressDialog.done)
		self._progressDialog = None
		wx.CallAfter(UpdateResultDialog, gui.mainFrame, info, False)


class AutoUpdateChecker(UpdateChecker):
	"""Automatically check for an updated version of LNVDA.
	To use, create a single instance and maintain a reference to it.
	Checks will then be performed automatically.
	"""

	AUTO = True

	def __init__(self):
		self._checkTimer = gui.NonReEntrantTimer(self.check)
		# If the system time is earlier than the last check, treat the last check as being right now,
		# so the next is tomorrow.
		secsSinceLast = max(time.time() - state["lastCheck"], 0)
		secsTillNext = CHECK_INTERVAL - int(min(secsSinceLast, CHECK_INTERVAL))
		self._checkTimer.Start(secsTillNext * 1000, True)

	def terminate(self):
		self._checkTimer.Stop()
		self._checkTimer = None

	def setNextCheck(self, isRetry=False):
		# Timers must be manipulated from the main thread.
		wx.CallAfter(self._checkTimer.Stop)
		wx.CallAfter(self._checkTimer.Start, (RETRY_INTERVAL if isRetry else CHECK_INTERVAL) * 1000, True)

	def _started(self):
		log.info("Performing automatic update check")

	def _error(self):
		self.setNextCheck(isRetry=True)

	def _result(self, info: UpdateInfo | None) -> None:
		if not info:
			return
		if info.version == state["dontRemindVersion"]:
			return
		wx.CallAfter(UpdateResultDialog, gui.mainFrame, info, True)


class UpdateResultDialog(
	DpiScalingHelperMixinWithoutInit,
	gui.contextHelp.ContextHelpMixin,
	wx.Dialog,  # wxPython does not seem to call base class initializer, put last in MRO
):
	helpId = "GeneralSettingsCheckForUpdates"

	def __init__(self, parent, updateInfo: UpdateInfo | None, auto: bool) -> None:
		# Translators: The title of the dialog informing the user about an NVDA update.
		super().__init__(parent, title=_("NVDA Update"))
		self.updateInfo = updateInfo
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		sHelper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		text = sHelper.addItem(wx.StaticText(self))
		bHelper = guiHelper.ButtonHelper(wx.HORIZONTAL)
		if updateInfo is None:
			# Translators: A message indicating that no update to NVDA is available.
			message = _("No update available.")
		else:
			# Translators: A message indicating that an updated version of NVDA is available.
			# {version} will be replaced with the version; e.g. 2011.3.
			message = _("NVDA version {version} is available.").format(version=updateInfo.version)
			bHelper.addButton(
				self,
				# Translators: The label of a button to download an NVDA update.
				label=_("&Download update"),
			).Bind(wx.EVT_BUTTON, self.onDownloadButton)
			if updateInfo.pageUrl:
				bHelper.addButton(
					self,
					# Translators: The label of a button that opens the page of an LNVDA release, with its notes.
					label=_("&Release notes"),
				).Bind(wx.EVT_BUTTON, self.onReleaseNotesButton)
			if auto:
				# The user might not want to wait for a download right now, so give the option to be reminded later.
				# Translators: The label of a button to remind the user later about performing some action.
				remindMeButton = bHelper.addButton(self, label=_("Remind me &later"))
				remindMeButton.Bind(wx.EVT_BUTTON, self.onLaterButton)
				remindMeButton.SetFocus()
		text.SetLabel(message)
		text.Wrap(self.scaleSize(500))
		sHelper.addDialogDismissButtons(bHelper)
		# Translators: The label of a button to close a dialog.
		closeButton = bHelper.addButton(self, wx.ID_CLOSE, label=_("&Close"))
		closeButton.Bind(wx.EVT_BUTTON, lambda evt: self.Close())
		self.Bind(wx.EVT_CLOSE, lambda evt: self.Destroy())
		self.EscapeId = wx.ID_CLOSE
		mainSizer.Add(sHelper.sizer, border=guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
		self.Sizer = mainSizer
		mainSizer.Fit(self)
		self.CentreOnScreen()
		self.Show()

	def onDownloadButton(self, evt):
		UpdateDownloader(self.updateInfo).start()
		self.Destroy()

	def onReleaseNotesButton(self, evt):
		from linuxPlatform.files import startfile

		startfile(self.updateInfo.pageUrl)

	def onLaterButton(self, evt):
		state["dontRemindVersion"] = None
		saveState()
		self.Close()


# Downloading and installing.


def downloadDir() -> Path:
	"""The user's Downloads directory, or their home where they have none."""
	try:
		from gi.repository import GLib

		found = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
	except (ImportError, ValueError, AttributeError):
		found = None
	return Path(found) if found and os.path.isdir(found) else Path.home()


class UpdateDownloader:
	"""Downloads the package of an update, with a progress dialog, then offers to install it."""

	def __init__(self, updateInfo: UpdateInfo):
		self.updateInfo = updateInfo
		self.destPath = downloadDir() / updateInfo.fileName
		self._shouldCancel = False

	def start(self):
		self._progressDialog = wx.ProgressDialog(
			# Translators: The title of the dialog displayed while downloading an NVDA update.
			_("Downloading Update"),
			# Translators: The progress message indicating that a connection is being established.
			_("Connecting"),
			# PD_AUTO_HIDE is required because ProgressDialog.Update blocks at 100%
			# and waits for the user to press the Close button.
			style=wx.PD_CAN_ABORT | wx.PD_ELAPSED_TIME | wx.PD_REMAINING_TIME | wx.PD_AUTO_HIDE,
			parent=gui.mainFrame,
		)
		self._progressDialog.CentreOnScreen()
		self._progressDialog.Raise()
		t = threading.Thread(name=f"{self.__class__.__module__}.{self.start.__qualname__}", target=self._bg)
		t.daemon = True
		t.start()

	def _updateProgress(self, done: int, total: int) -> None:
		if not self._progressDialog:
			return
		percent = int(done / total * 100) if total else 0
		# Translators: The progress message indicating that a download is in progress.
		keepGoing, _skip = self._progressDialog.Update(min(percent, 99), _("Downloading"))
		if not keepGoing:
			self._shouldCancel = True

	def _download(self) -> None:
		import requests

		info = self.updateInfo
		partial = self.destPath.with_name(f".{self.destPath.name}.part")
		digest = hashlib.sha256()
		received = 0
		with requests.get(
			info.downloadUrl,
			headers={"User-Agent": "LNVDA update check"},
			stream=True,
			timeout=TIMEOUT,
		) as response:
			response.raise_for_status()
			total = info.size or int(response.headers.get("Content-Length") or 0)
			with open(partial, "wb") as f:
				for chunk in response.iter_content(65536):
					if self._shouldCancel:
						break
					f.write(chunk)
					digest.update(chunk)
					received += len(chunk)
					wx.CallAfter(self._updateProgress, received, total)
		if self._shouldCancel:
			partial.unlink(missing_ok=True)
			return
		if (info.size and received != info.size) or (info.sha256 and digest.hexdigest() != info.sha256):
			partial.unlink(missing_ok=True)
			raise OSError("the downloaded package is not the one GitHub lists")
		os.replace(partial, self.destPath)

	def _bg(self):
		try:
			self._download()
		except Exception:  # noqa: BLE001 - whatever stops a download is reported to the user as a failed download.
			log.debugWarning("Error downloading update", exc_info=True)
			wx.CallAfter(self._error)
			return
		wx.CallAfter(self._done)

	def _closeProgress(self) -> None:
		if self._progressDialog:
			self._progressDialog.Hide()
			self._progressDialog.Destroy()
			self._progressDialog = None

	def _error(self):
		self._closeProgress()
		gui.messageBox(
			# Translators: A message indicating that an error occurred while downloading an update to NVDA.
			_("Error downloading update."),
			# Translators: The title of an error message dialog.
			_("Error"),
			wx.OK | wx.ICON_ERROR,
		)

	def _done(self):
		self._closeProgress()
		if self._shouldCancel:
			return
		UpdateInstallDialog(gui.mainFrame, self.updateInfo.version, self.destPath)


def installCommand(package: Path) -> list[str] | None:
	"""The command that installs the package as administrator, or None where polkit's pkexec is missing."""
	pkexec = shutil.which("pkexec")
	aptGet = shutil.which("apt-get") or "/usr/bin/apt-get"
	if pkexec is None:
		return None
	return [pkexec, aptGet, "install", "-y", str(package.resolve())]


class UpdateInstallDialog(
	DpiScalingHelperMixinWithoutInit,
	gui.contextHelp.ContextHelpMixin,
	wx.Dialog,  # wxPython does not seem to call base class initializer, put last in MRO
):
	"""Offers to install a downloaded package, and then restarts LNVDA."""

	helpId = "GeneralSettingsCheckForUpdates"

	def __init__(self, parent, version: str, package: Path):
		# Translators: The title of the dialog asking the user to apply an NVDA update.
		super().__init__(parent, title=_("NVDA Update"))
		self.package = package
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		sHelper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		message = _(
			# Translators: A message indicating that an update to NVDA is ready to be applied.
			"Update to NVDA version {version} is ready to be applied.\n",
		).format(version=version)
		message += _(
			# Translators: Explains how an LNVDA update is installed. {path} is where the package was saved.
			"The package was saved as {path}. Installing it asks for your password, then LNVDA restarts.",
		).format(path=package)
		text = sHelper.addItem(wx.StaticText(self, label=message))
		text.Wrap(self.scaleSize(500))
		bHelper = sHelper.addDialogDismissButtons(guiHelper.ButtonHelper(wx.HORIZONTAL))
		# Translators: The label of a button to update NVDA.
		updateButton = bHelper.addButton(self, wx.ID_OK, label=_("&Update now"))
		updateButton.Bind(wx.EVT_BUTTON, self.onUpdateButton)
		updateButton.SetFocus()
		# Translators: The label of a button to postpone an NVDA update.
		postponeButton = bHelper.addButton(self, wx.ID_CLOSE, label=_("&Postpone update"))
		postponeButton.Bind(wx.EVT_BUTTON, lambda evt: self.Close())
		self.Bind(wx.EVT_CLOSE, lambda evt: self.Destroy())
		self.EscapeId = wx.ID_CLOSE
		mainSizer.Add(sHelper.sizer, border=guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
		self.Sizer = mainSizer
		mainSizer.Fit(self)
		self.CentreOnScreen()
		self.Show()

	def onUpdateButton(self, evt):
		self.Destroy()
		command = installCommand(self.package)
		if command is None:
			_showManualInstall(self.package)
			return
		progress = gui.IndeterminateProgressDialog(
			gui.mainFrame,
			# Translators: The title of the dialog displayed while an LNVDA update installs.
			_("Installing Update"),
			# Translators: The progress message displayed while an LNVDA update installs.
			_("Installing update"),
		)

		def install():
			try:
				done = subprocess.run(
					command,
					stdin=subprocess.DEVNULL,
					capture_output=True,
					text=True,
					check=False,
				)
			except OSError:
				log.exception("Could not run the update's installation")
				ok = False
			else:
				ok = done.returncode == 0
				if not ok:
					log.error(f"Installing the update failed ({done.returncode}): {done.stderr.strip()}")
			wx.CallAfter(finish, ok)

		def finish(ok: bool):
			progress.done()
			if ok:
				core.restart()
			else:
				_showManualInstall(self.package)

		threading.Thread(target=install, name="LNVDA update installation", daemon=True).start()


def _showManualInstall(package: Path) -> None:
	gui.messageBox(
		_(
			# Translators: Shown when an LNVDA update could not be installed for the user.
			# {command} is the command that installs it from a terminal.
			"LNVDA could not install the update. You can install it from a terminal with:\n{command}",
		).format(command=f"sudo apt install {package.resolve()}"),
		# Translators: The title of the dialog informing the user about an NVDA update.
		_("NVDA Update"),
		wx.OK | wx.ICON_WARNING,
	)


autoChecker: AutoUpdateChecker | None = None


def initialize():
	global autoChecker
	loadState()
	if config.conf["update"]["autoCheck"]:
		autoChecker = AutoUpdateChecker()


def terminate():
	global state, autoChecker
	state = {}
	if autoChecker:
		autoChecker.terminate()
		autoChecker = None


if installedVersion() is None:
	raise RuntimeError("update checking is only for the copy that the lnvda package installed")
