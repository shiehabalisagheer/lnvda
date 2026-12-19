"""The GDM preference belongs to the machine and uses the installed administrator helper."""

import subprocess
import time
from pathlib import Path

import harness
import pytest


def test_preferenceChangesOnlyWhenRequested(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from pathlib import Path
from linuxPlatform import gdmAutostart

marker = Path.cwd() / "enabled"
gdmAutostart._FLAG = marker
gdmAutostart.gdmHelper = "/usr/lib/linda-gdm/linda-set-gdm-autostart"
calls = []


def run(argv, *, check):
	assert check
	calls.append(argv)
	if argv[-1] == "enable":
		marker.touch()
	else:
		marker.unlink()


gdmAutostart.subprocess.run = run
assert not gdmAutostart.isEnabled()
gdmAutostart.setEnabled(False)
gdmAutostart.setEnabled(True)
assert gdmAutostart.isEnabled()
gdmAutostart.setEnabled(True)
gdmAutostart.setEnabled(False)
assert not gdmAutostart.isEnabled()
result = calls
""",
		prepare="none",
	)
	assert done.error is None, done.error
	assert done.value == [
		["pkexec", "--disable-internal-agent", "/usr/lib/linda-gdm/linda-set-gdm-autostart", "enable"],
		["pkexec", "--disable-internal-agent", "/usr/lib/linda-gdm/linda-set-gdm-autostart", "disable"],
	]


def test_greeterArguments(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
import os
import sys
import tempfile
from pathlib import Path
import linda
from linuxPlatform import displayServer, gdmAutostart, session
from argsParsing import getParser

result = []
for args, enabled in (
	(["say", "--gdm-greeter"], True),
	(["--gdm-greeter"], False),
	(["--lightdm-greeter", "--quit"], True),
	(["--lightdm-greeter"], False),
	(["--sddm-greeter"], False),
):
	sys.argv = ["linda", *args]
	gdmAutostart.isEnabled = lambda: enabled
	try:
		linda.main()
	except SystemExit as error:
		result.append(error.code)

session.isGreeter = lambda: True
displayServer.isWayland = lambda: True
os.environ.pop("XDG_RUNTIME_DIR", None)
try:
	linda._greeterArguments("--gdm-greeter")
except SystemExit as error:
	result.append(error.code)
# LightDM's greeter runs on X11 alone, so a Wayland greeter is not one of its. SDDM runs its greeter on
# either, and Linda starts beside both: here it fails for want of a runtime directory.
for option in ("--lightdm-greeter", "--sddm-greeter"):
	try:
		linda._greeterArguments(option)
	except SystemExit as error:
		result.append(error.code)

with tempfile.TemporaryDirectory() as runtime:
	os.environ["XDG_RUNTIME_DIR"] = runtime
	for option, wayland, variable in (
		("--gdm-greeter", True, "LINDA_GDM_GREETER"),
		("--lightdm-greeter", False, "LINDA_LIGHTDM_GREETER"),
		("--sddm-greeter", False, "LINDA_SDDM_GREETER"),
		("--sddm-greeter", True, "LINDA_SDDM_GREETER"),
	):
		displayServer.isWayland = lambda: wayland
		argv, configuration = linda._greeterArguments(option)
		options = getParser().parse_args(argv)
		result.append([
			options.secure, options.minimal, options.disableAddons,
			Path(options.configPath).parent == Path(runtime),
			Path(options.configPath).stat().st_mode & 0o777,
			os.environ.pop(variable),
		])
		configuration.cleanup()
		os.environ.pop("LINDA_GDM_GREETER", None)
		os.environ.pop("LINDA_LIGHTDM_GREETER", None)
		os.environ.pop("LINDA_SDDM_GREETER", None)
		result.append([session.isGdmGreeter(), session.isLightdmGreeter(), session.isSddmGreeter()])
os.environ["LINDA_LIGHTDM_GREETER"] = "1"
result.append([session.isGdmGreeter(), session.isLightdmGreeter(), session.isSddmGreeter()])
os.environ.pop("LINDA_LIGHTDM_GREETER")
os.environ["LINDA_SDDM_GREETER"] = "1"
result.append([session.isGdmGreeter(), session.isLightdmGreeter(), session.isSddmGreeter()])
# The compositor keeps the keys from GDM's reader, and from SDDM's on Wayland alone.
for wayland in (False, True):
	displayServer.isWayland = lambda wayland=wayland: wayland
	result.append(session.isKeylessGreeter())
os.environ.pop("LINDA_SDDM_GREETER")
os.environ["LINDA_LIGHTDM_GREETER"] = "1"
result.append(session.isKeylessGreeter())
""",
		prepare="appDir",
	)
	assert done.error is None, done.error
	assert done.value == [
		1,
		0,
		1,
		0,
		0,
		1,
		0,
		1,
		[True, True, True, True, 0o700, "1"],
		[False, False, False],
		[True, True, True, True, 0o700, "1"],
		[False, False, False],
		[True, True, True, True, 0o700, "1"],
		[False, False, False],
		[True, True, True, True, 0o700, "1"],
		[False, False, False],
		[False, True, False],
		[False, False, True],
		False,
		True,
		False,
	]


WRAPPER = Path(__file__).parents[2] / "linux" / "lightdm" / "linda-lightdm-greeter"


def _wrapper(tmp_path: Path, *, stock: bool, reader: str) -> Path:
	"""The LightDM wrapper with its paths inside tmp_path, and a reader that records what it was given."""
	flag = tmp_path / "enabled"
	python = tmp_path / "python3"
	python.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/reader\n{reader}\n')
	python.chmod(0o755)
	stockWrapper = tmp_path / "stock"
	if stock:
		stockWrapper.write_text(f'#!/bin/sh\necho stock >> {tmp_path}/order\nexec "$@"\n')
		stockWrapper.chmod(0o755)
	text = WRAPPER.read_text(encoding="utf-8")
	for old, new in (
		("/usr/lib/lightdm/lightdm-greeter-session", str(stockWrapper)),
		("/etc/linda-gdm-enabled", str(flag)),
		("/usr/bin/python3", str(python)),
	):
		assert old in text, old
		text = text.replace(old, new)
	wrapper = tmp_path / "wrapper"
	wrapper.write_text(text)
	wrapper.chmod(0o755)
	return wrapper


def _greet(tmp_path: Path, wrapper: Path) -> list[str]:
	greeter = tmp_path / "greeter"
	greeter.write_text(f'#!/bin/sh\necho "greeter $$ $*" >> {tmp_path}/order\n')
	greeter.chmod(0o755)
	done = subprocess.run(
		[str(wrapper), str(greeter), "a b", "c"],
		env={"PATH": "/usr/bin:/bin", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"},
		check=False,
		timeout=30,
	)
	assert done.returncode == 0
	return (tmp_path / "order").read_text().splitlines()


@pytest.mark.parametrize("stock", [True, False])
def test_lightdmWrapperStartsTheGreeterWhatever(tmp_path: Path, stock: bool):
	"""Turned off, nothing but the greeter starts. A reader that fails never keeps it from starting."""
	wrapper = _wrapper(tmp_path, stock=stock, reader="exit 1")
	order = _greet(tmp_path, wrapper)
	assert order[-1].endswith(" a b c") and order[-1].startswith("greeter ")
	assert order[:-1] == (["stock"] if stock else [])
	assert not (tmp_path / "reader").exists()
	(tmp_path / "enabled").touch()
	(tmp_path / "order").unlink()
	order = _greet(tmp_path, wrapper)
	greeterPid = order[-1].split()[1]
	for _ in range(100):
		if (tmp_path / "reader").exists():
			break
		time.sleep(0.05)
	# The reader watches the process that the greeter replaces, which keeps its ID.
	assert (tmp_path / "reader").read_text().split() == [
		"-ISB",
		"/usr/lib/linda-gdm/launch.py",
		"--lightdm-reader",
		greeterPid,
	]
	assert order[-1] == f"greeter {greeterPid} a b c"


def test_displayManager(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
import os
from pathlib import Path
from linuxPlatform import gdmAutostart

work = Path.cwd()
unit = work / "display-manager.service"
default = work / "default-display-manager"
gdmAutostart._DISPLAY_MANAGER_UNIT = str(unit)
gdmAutostart._DEFAULT_DISPLAY_MANAGER = str(default)
result = [gdmAutostart.displayManager()]
default.write_text("/usr/sbin/lightdm\\n")
result.append(gdmAutostart.displayManager())
for target in ("/usr/lib/systemd/system/gdm3.service", "/lib/systemd/system/gdm.service", "sddm.service"):
	unit.unlink(missing_ok=True)
	unit.symlink_to(target)
	result.append(gdmAutostart.displayManager())
""",
		prepare="none",
	)
	assert done.error is None, done.error
	assert done.value == [None, "lightdm", "gdm", "gdm", "sddm"]


def test_greeterMasksEditableObjectsAndDiscardsTextChangeData(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from types import SimpleNamespace
import api  # Initialize NVDAObjects through its normal import order.
import core
from controlTypes import Role, State
from linuxPlatform import session
from linuxPlatform.atspi import handler
from linuxPlatform.atspi.client import Node
from NVDAObjects.AtSpi import AtSpi

core.requestPump = lambda **kwargs: None
handler._isPasswordText = lambda source: False
node = Node(":1.5", "/field", None)
field = SimpleNamespace(
	role=Role.EDITABLETEXT, atspiRole="text", atspiStates={"editable"}, atspiAttributes={},
)
result = []
for greeter in (True, False):
	session.isGdmGreeter = lambda: greeter
	handler._onEvent("object:text-changed:insert", node, 0, 1, "x")
	result.append([State.PROTECTED in AtSpi._get_states(field), handler._queue.pop()[-1]])
field.atspiRole = "password text"
result.append(State.PROTECTED in AtSpi._get_states(field))
""",
	)
	assert done.error is None, done.error
	assert done.value == [[True, None], [False, "x"], True]


def test_greeterRestartsAfterCrashAndReactivation(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from types import SimpleNamespace
from linuxPlatform import gdmSupervisor as gdm

events = []
scheduled = []
active = True


class Reader:
	def wait_async(self, cancellable, callback):
		self.callback = callback

	def wait_finish(self, result):
		pass

	def send_signal(self, number):
		events.append("stop")


def schedule(delay, callback, *args):
	scheduled.append((callback, args))
	return len(scheduled)


def spawn(*args):
	events.append("start")
	return Reader()


gdm.GLib = SimpleNamespace(
	MainLoop=lambda: None, timeout_add=schedule, timeout_add_seconds=schedule, SOURCE_REMOVE=False,
)
gdm.Gio = SimpleNamespace(Subprocess=SimpleNamespace(new=spawn), SubprocessFlags=SimpleNamespace(NONE=0))
gdm.gdmAutostart.isEnabled = lambda: True
gdm._property = lambda session, property: active
supervisor = gdm.Supervisor(SimpleNamespace(get_name_owner=lambda: "logind"), ["reader"])
supervisor.update()
supervisor.update()
supervisor.reader.callback(supervisor.reader, None)
callback, args = scheduled.pop()
callback(*args)
active = False
supervisor.update()
supervisor.reader.callback(supervisor.reader, None)
callback, args = scheduled.pop()
callback(*args)
active = True
supervisor.update()
result = events
""",
		prepare="appDir",
	)
	assert done.error is None, done.error
	assert done.value == ["start", "start", "stop", "start"]


def test_cancelledAuthorizationKeepsOtherSettings(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from subprocess import CalledProcessError
from types import SimpleNamespace
import api  # Initialize NVDAObjects before the GUI modules.
import config
from gui import settingsDialogs
from linuxPlatform import gdmAutostart
import systemUtils
import wx


def cancel(*args):
	raise CalledProcessError(126, ["pkexec"])


messages = []
checkbox = SimpleNamespace(checked=False)
checkbox.IsChecked = lambda: checkbox.checked
checkbox.SetValue = lambda value: setattr(checkbox, "checked", value)
checkbox.GetLabelText = lambda: "Start LNVDA at the GNOME login screen"
enabled = SimpleNamespace(IsEnabled=lambda: False)
panel = SimpleNamespace(
	startAtGdmCheckBox=checkbox,
	languageList=SimpleNamespace(GetSelection=lambda: 0),
	languageNames=[("Windows", "User default")],
	saveOnExitCheckBox=SimpleNamespace(IsChecked=lambda: True),
	askToExitCheckBox=SimpleNamespace(IsChecked=lambda: True),
	playStartAndExitSoundsCheckBox=SimpleNamespace(IsChecked=lambda: False),
	startAfterLogonCheckBox=enabled,
)
gdmAutostart.isEnabled = lambda: True
systemUtils.ExecAndPump = cancel
wx.GetTopLevelParent = lambda panel: SimpleNamespace(Disable=lambda: None, Enable=lambda: None)
wx.CallAfter = lambda function, *args: messages.append(args)
settingsDialogs.languageHandler.isLanguageForced = lambda: True
settingsDialogs.GeneralSettingsPanel.onSave(panel)
result = [checkbox.checked, config.conf["general"]["playStartAndExitSounds"], len(messages)]
""",
	)
	assert done.error is None, done.error
	assert done.value == [True, False, 1]
