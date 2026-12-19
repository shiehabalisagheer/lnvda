"""What NVDA leaves for the Chromium and Electron programs started while no screen reader runs: the
variable that makes them join the accessibility bus, for this session and for those to come. And what
it switches on in the accessibility status as it starts."""

from pathlib import Path

import harness


def test_laterProgramsAreGivenTheVariable(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
import os
from pathlib import Path
from linuxPlatform.atspi import status

calls = []


class Bus:
	def call_sync(self, name, path, interface, method, value, *rest):
		calls.append([interface, method, value.unpack()])


status._sessionBus = lambda: Bus()
os.environ["XDG_CONFIG_HOME"] = str(Path.cwd() / "config")
path = Path(status._environmentFile())
status.keepOnForLaterPrograms()
result = [str(path.relative_to(Path.cwd())), path.read_text(encoding="utf-8").splitlines()[-1], list(calls)]
# A file already there is the user's, whatever it says.
path.write_text("ACCESSIBILITY_ENABLED=0\\n", encoding="utf-8")
status.keepOnForLaterPrograms()
result.append(path.read_text(encoding="utf-8"))
result.append(sorted(os.listdir(path.parent)))
""",
		prepare="none",
	)
	assert done.error is None, done.error
	assert done.value == [
		"config/environment.d/60-lnvda-accessibility.conf",
		"ACCESSIBILITY_ENABLED=1",
		[
			["org.freedesktop.DBus", "UpdateActivationEnvironment", [{"ACCESSIBILITY_ENABLED": "1"}]],
			["org.freedesktop.systemd1.Manager", "SetEnvironment", [["ACCESSIBILITY_ENABLED=1"]]],
		],
		"ACCESSIBILITY_ENABLED=0\n",
		["60-lnvda-accessibility.conf"],
	]


def test_screenReaderEnabledIsSwitchedOnOnlyBesideSddmWaylandGreeter(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import session
from linuxPlatform.atspi import status

values = {}
calls = []


class Bus:
	def call_sync(self, name, path, interface, method, value, *rest):
		arguments = value.unpack()
		calls.append([method, *arguments[1:]])
		if method == "Get":
			return GLib.Variant("(v)", (GLib.Variant("b", values[arguments[1]]),))


from gi.repository import GLib

status._sessionBus = lambda: Bus()
result = []
for sddm, keyless in ((False, False), (True, False), (False, True), (True, True)):
	session.isSddmGreeter = lambda sddm=sddm: sddm
	session.isKeylessGreeter = lambda keyless=keyless: keyless
	values.update(IsEnabled=False, ScreenReaderEnabled=False)
	calls.clear()
	status.claim()
	result.append(list(calls))
# What is on already is left as it is.
values.update(IsEnabled=True, ScreenReaderEnabled=True)
calls.clear()
status.claim()
result.append(list(calls))
""",
		prepare="none",
	)
	assert done.error is None, done.error
	onlyEnabled = [["Get", "IsEnabled"], ["Set", "IsEnabled", True]]
	both = [*onlyEnabled, ["Get", "ScreenReaderEnabled"], ["Set", "ScreenReaderEnabled", True]]
	assert done.value == [
		onlyEnabled,
		onlyEnabled,
		onlyEnabled,
		both,
		[["Get", "IsEnabled"], ["Get", "ScreenReaderEnabled"]],
	]
