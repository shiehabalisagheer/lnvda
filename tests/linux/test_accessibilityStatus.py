"""What NVDA leaves for the Chromium and Electron programs started while no screen reader runs: the
variable that makes them join the accessibility bus, for this session and for those to come."""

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
