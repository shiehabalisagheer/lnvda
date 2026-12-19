"""Linda beside SDDM's greeter: finding the greeter, the reader's environment and its supervision."""

from pathlib import Path

import harness


def test_findsAnX11OrWaylandGreeterOfItsOwn(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from pathlib import Path
from linuxPlatform import sddmSupervisor

proc = Path.cwd() / "proc"
def process(pid, comm, **environ):
	entry = proc / str(pid)
	entry.mkdir(parents=True)
	(entry / "comm").write_text(comm + "\\n")
	(entry / "environ").write_bytes(b"".join(f"{k}={v}".encode() + b"\\0" for k, v in environ.items()))

(proc / "self").mkdir(parents=True)
process(10, "plasmashell", XDG_SESSION_CLASS="greeter", XDG_SESSION_TYPE="x11", DISPLAY=":0")
# A greeter whose session names no display of its kind is not one Linda can start beside.
process(11, "sddm-greeter-qt", XDG_SESSION_CLASS="greeter", XDG_SESSION_TYPE="wayland", DISPLAY=":1")
process(12, "sddm-greeter", XDG_SESSION_CLASS="user", XDG_SESSION_TYPE="x11", DISPLAY=":0")
process(13, "sddm-greeter", XDG_SESSION_CLASS="greeter", XDG_SESSION_TYPE="tty")
result = [sddmSupervisor.findGreeter(proc)]
process(14, "sddm-greeter-qt", XDG_SESSION_CLASS="greeter", XDG_SESSION_TYPE="x11", DISPLAY=":0", XAUTHORITY="/run/sddm/xauth")
result.append(sddmSupervisor.findGreeter(proc))
result.append(sddmSupervisor.findGreeter(proc, uid=proc.stat().st_uid + 1))
(proc / "14" / "comm").write_text("bash\\n")
process(15, "sddm-greeter-qt", XDG_SESSION_CLASS="greeter", XDG_SESSION_TYPE="wayland", WAYLAND_DISPLAY="wayland-0")
result.append(sddmSupervisor.findGreeter(proc))
result.append(sddmSupervisor.readerEnvironment(
	{"DISPLAY": ":0", "XAUTHORITY": "/a", "LC_TIME": "C", "PATH": "/evil", "XDG_SESSION_CLASS": "user"},
	{"HOME": "/var/lib/sddm", "PATH": "/usr/bin", "DISPLAY": ":9"},
))
result.append(sddmSupervisor.readerEnvironment(
	{"WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland", "QT_QPA_PLATFORM": "evil"},
	{"HOME": "/var/lib/sddm"},
))
""",
		prepare="none",
	)
	assert done.error is None, done.error
	assert done.value == [
		None,
		[
			14,
			{
				"XDG_SESSION_CLASS": "greeter",
				"XDG_SESSION_TYPE": "x11",
				"DISPLAY": ":0",
				"XAUTHORITY": "/run/sddm/xauth",
			},
		],
		None,
		[
			15,
			{"XDG_SESSION_CLASS": "greeter", "XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"},
		],
		{
			"HOME": "/var/lib/sddm",
			"PATH": "/usr/bin",
			"DISPLAY": ":0",
			"XAUTHORITY": "/a",
			"LC_TIME": "C",
			"XDG_SESSION_CLASS": "greeter",
		},
		{
			"HOME": "/var/lib/sddm",
			"WAYLAND_DISPLAY": "wayland-0",
			"XDG_SESSION_TYPE": "wayland",
			"XDG_SESSION_CLASS": "greeter",
		},
	]


def test_readerFollowsEachGreeter(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from types import SimpleNamespace
from linuxPlatform import sddmSupervisor as sddm

events = []
greeters = {"found": (100, {"DISPLAY": ":0", "XDG_SESSION_CLASS": "greeter"})}
living = {100}


class Reader:
	def wait_async(self, cancellable, callback):
		self.callback = callback

	def wait_finish(self, result):
		pass

	def send_signal(self, number):
		events.append("stop")


class Launcher:
	def set_environ(self, environ):
		events.append(sorted(item for item in environ if item.startswith(("DISPLAY", "XDG_SESSION_CLASS"))))

	def spawnv(self, command):
		events.append(["start", *command])
		return Reader()


sddm.GLib = SimpleNamespace(
	MainLoop=lambda: None, timeout_add_seconds=lambda *args: None, SOURCE_CONTINUE=True, SOURCE_REMOVE=False,
)
sddm.Gio = SimpleNamespace(
	SubprocessLauncher=SimpleNamespace(new=lambda flags: Launcher()), SubprocessFlags=SimpleNamespace(NONE=0),
)
sddm.gdmAutostart.isEnabled = lambda: True
supervisor = sddm.Supervisor(["reader"], find=lambda: greeters["found"], alive=lambda pid: pid in living)
supervisor.poll()
supervisor.poll()
# The greeter leaves once someone signs in, and the reader with it.
living.clear()
greeters["found"] = None
supervisor.poll()
supervisor.poll()
supervisor.reader.callback(supervisor.reader, None)
supervisor.poll()
# Signing out brings another greeter.
greeters["found"] = (200, {"DISPLAY": ":1", "XDG_SESSION_CLASS": "greeter"})
living.add(200)
supervisor.poll()
# A reader that fails is started again beside the same greeter.
supervisor.reader.callback(supervisor.reader, None)
supervisor.poll()
result = events
""",
		prepare="none",
	)
	assert done.error is None, done.error
	assert done.value == [
		["DISPLAY=:0", "XDG_SESSION_CLASS=greeter"],
		["start", "reader"],
		"stop",
		["DISPLAY=:1", "XDG_SESSION_CLASS=greeter"],
		["start", "reader"],
		["DISPLAY=:1", "XDG_SESSION_CLASS=greeter"],
		["start", "reader"],
	]
