"""Keep a secure reader running beside each SDDM greeter that this user runs.

SDDM starts its greeter itself, with no wrapper of a distribution's choosing and no autostart. So the
system's service manager starts this supervisor for SDDM's own user, once the greeter's login session
gives that user one, and the supervisor starts the reader beside each greeter it finds, in that
greeter's display and session.
"""

import fcntl
import os
import signal
import sys
from pathlib import Path

from gi.repository import Gio, GLib

from . import gdmAutostart
from .gdmSupervisor import runtimeDirectory
from .quitSignals import _signalAdd

#: The greeter's program name, which the kernel cuts to 15 characters: sddm-greeter, or Qt 6's.
_GREETER_NAME = "sddm-greeter"
_POLL_SECONDS = 2
#: What the reader takes from the greeter's environment, over the supervisor's own.
_GREETER_VARIABLES = (
	"DBUS_SESSION_BUS_ADDRESS",
	"DISPLAY",
	"LANG",
	"LANGUAGE",
	"XAUTHORITY",
	"XDG_SEAT",
	"XDG_SESSION_CLASS",
	"XDG_SESSION_ID",
	"XDG_SESSION_TYPE",
	"WAYLAND_DISPLAY",
)


def _readEnviron(path: Path) -> dict[str, str]:
	environ = {}
	for entry in path.read_bytes().split(b"\0"):
		key, sep, value = entry.partition(b"=")
		if sep:
			environ[key.decode(errors="replace")] = value.decode(errors="replace")
	return environ


def findGreeter(proc: Path = Path("/proc"), uid: int | None = None) -> tuple[int, dict[str, str]] | None:
	"""The process ID and environment of an SDDM greeter of this user, on X11 or Wayland, or None."""
	uid = os.getuid() if uid is None else uid
	for entry in sorted(proc.iterdir(), key=lambda path: path.name):
		if not entry.name.isdigit():
			continue
		try:
			if entry.stat().st_uid != uid:
				continue
			if not (entry / "comm").read_text().strip().startswith(_GREETER_NAME):
				continue
			environ = _readEnviron(entry / "environ")
		except OSError:
			continue
		if environ.get("XDG_SESSION_CLASS") != "greeter":
			continue
		# On Wayland the compositor keeps the keys, and Linda reads the greeter over AT-SPI alone.
		display = {"x11": "DISPLAY", "wayland": "WAYLAND_DISPLAY"}.get(environ.get("XDG_SESSION_TYPE", ""))
		if display is None or not environ.get(display):
			continue
		return int(entry.name), environ
	return None


def readerEnvironment(greeter: dict[str, str], own: dict[str, str]) -> dict[str, str]:
	environment = dict(own)
	for key, value in greeter.items():
		if key in _GREETER_VARIABLES or key.startswith("LC_"):
			environment[key] = value
	environment["XDG_SESSION_CLASS"] = "greeter"
	return environment


class Supervisor:
	def __init__(self, command, find=findGreeter, alive=None):
		self.command = command
		self.find = find
		self.alive = alive or (lambda pid: os.path.isdir(f"/proc/{pid}"))
		self.loop = GLib.MainLoop()
		self.reader = None
		self.greeter = None
		self.signalled = None
		self.stopping = False

	def poll(self, *_args):
		if self.reader is None:
			if not self.stopping and gdmAutostart.isEnabled():
				self._start()
		elif self.signalled is not self.reader and (
			self.stopping or not self.alive(self.greeter) or not gdmAutostart.isEnabled()
		):
			self.signalled = self.reader
			self.reader.send_signal(signal.SIGTERM)
			GLib.timeout_add_seconds(3, self._kill, self.reader)
		return GLib.SOURCE_CONTINUE

	def _start(self):
		found = self.find()
		if found is None:
			return
		pid, environ = found
		launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
		environment = readerEnvironment(environ, dict(os.environ))
		launcher.set_environ([f"{key}={value}" for key, value in environment.items()])
		try:
			self.reader = launcher.spawnv(self.command)
		except GLib.Error as error:
			print(f"LNVDA SDDM: could not start the reader: {error.message}", file=sys.stderr)
			return
		self.greeter = pid
		self.reader.wait_async(None, self._readerExited)

	def _kill(self, reader):
		if self.reader is reader:
			reader.force_exit()
		return GLib.SOURCE_REMOVE

	def _readerExited(self, reader, result):
		reader.wait_finish(result)
		if self.reader is reader:
			self.reader = None
			self.greeter = None
		if self.stopping:
			self.loop.quit()

	def stop(self, *_args):
		self.stopping = True
		if self.reader is None:
			self.loop.quit()
		else:
			self.poll()
		return GLib.SOURCE_REMOVE

	def run(self):
		for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
			_signalAdd(GLib.PRIORITY_HIGH, number, self.stop, number)
		GLib.timeout_add_seconds(_POLL_SECONDS, self.poll)
		self.poll()
		self.loop.run()


def main():
	try:
		runtime = runtimeDirectory()
		with (runtime / "linda-sddm.lock").open("a") as lock:
			try:
				fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
			except BlockingIOError:
				return
			command = [
				"/usr/bin/python3",
				"-ISB",
				"/usr/lib/linda-gdm/launch.py",
				"--sddm-reader",
				str(os.getpid()),
			]
			Supervisor(command).run()
	except (OSError, GLib.Error) as error:
		sys.exit(f"LNVDA SDDM: {error}")
