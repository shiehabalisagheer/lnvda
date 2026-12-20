"""The login screen's supervisor: which greeter session it watches, and the reader it keeps running there.

GDM starts linuxPlatform.gdmSupervisor in each greeter session. It finds its own session through logind,
starts the reader while that session is active and LNVDA is enabled at the login screen, starts it again
when it dies, stops it when the greeter is switched away from, and ends once the session does. These
tests hold it to that with a stand-in logind on a bus daemon of the test's own, which
DBUS_SYSTEM_BUS_ADDRESS names, and a stand-in GNOME session manager on the rig's session bus. The reader
is a small script that writes down when it starts and when it is asked to stop.

nix develop . -c tests/linux/rig python3 -m pytest tests/linux/test_gdmSupervisor.py
"""

import json
import os
from pathlib import Path

import harness

SERVICES = harness.HERE / "fixtures" / "greeterServices.py"
#: The rig's own bus configuration, which the stand-in system bus starts with rather than the host's.
RIG_SESSION_CONF = harness.HERE / "rig-session.conf"
OTHER_UID = os.getuid() + 1


def _session(sessionId: str, *, uid: int | None = None, seat: str = "seat0", kind: str = "greeter", **rest):
	return {
		"id": sessionId,
		"uid": os.getuid() if uid is None else uid,
		"seat": seat,
		"class": kind,
		"type": rest.get("type", "wayland"),
		"active": rest.get("active", True),
	}


#: Starts the stand-ins and defines the helpers the tests share.
PRELUDE = f"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SERVICES = {str(SERVICES)!r}
RIG_SESSION_CONF = {str(RIG_SESSION_CONF)!r}
started = []
# Not the current directory, which is source/ once the child is prepared.
work = Path(tempfile.mkdtemp(prefix="gdmSupervisor-"))


def service(*arguments):
	process = subprocess.Popen(
		[sys.executable, SERVICES, *arguments],
		stdin=subprocess.PIPE,
		stdout=subprocess.PIPE,
		# Not the child's, which the harness reads to its end: a stand-in left running would hold it open.
		stderr=open(work / f"{{arguments[0]}}{{len(started)}}.stderr", "w"),
		text=True,
	)
	started.append(process)
	assert process.stdout.readline().strip() == "ready"
	return process


def tell(process, command):
	process.stdin.write(command + "\\n")
	process.stdin.flush()
	line = process.stdout.readline().strip()
	if line.startswith("calls "):
		calls = json.loads(line.removeprefix("calls "))
		line = process.stdout.readline().strip()
		assert line == "done", line
		return calls
	assert line == "done", line


def startLogind(sessions):
	daemon = subprocess.Popen(
		["dbus-daemon", f"--config-file={{RIG_SESSION_CONF}}", "--nofork", "--print-address=1",
		"--address=unix:tmpdir=/tmp"],
		stdout=subprocess.PIPE,
		stderr=open(work / "bus.stderr", "w"),
		text=True,
	)
	started.append(daemon)
	address = daemon.stdout.readline().strip()
	os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = address
	return service("logind", address, json.dumps(sessions))


def stopServices():
	for process in reversed(started):
		if process.stdin:
			process.stdin.close()
		else:
			process.terminate()
		try:
			process.wait(5)
		except subprocess.TimeoutExpired:
			process.kill()
			process.wait()


def waitFor(condition, within=10.0):
	deadline = time.monotonic() + within
	while not condition():
		assert time.monotonic() < deadline, "timed out"
		time.sleep(0.05)


from linuxPlatform import gdmSupervisor as gdm
"""

#: A reader that writes "start PID" as it starts and "stop PID" when asked to stop, and then ends.
READER = """
import os
import signal
import sys
import time

log = sys.argv[1]


def stop(*_args):
	with open(log, "a") as out:
		out.write(f"stop {os.getpid()}\\n")
	os._exit(0)


signal.signal(signal.SIGTERM, stop)
with open(log, "a") as out:
	out.write(f"start {os.getpid()}\\n")
while True:
	time.sleep(1)
"""


def _run(tmp_path: Path, code: str, timeout: float = 120) -> harness.ChildResult:
	return harness.runChild(tmp_path, PRELUDE + code, prepare="appDir", timeout=timeout)


def test_theSupervisorWatchesOnlyThisUsersWaylandGreeterOnItsSeat(tmp_path: Path):
	sessions = [
		_session("other", uid=OTHER_UID),
		_session("seatless", seat=""),
		_session("user", kind="user"),
		_session("x11", type="x11"),
		_session("seat1", seat="seat1"),
		_session("idle", active=False),
		_session("greeter"),
	]
	done = _run(
		tmp_path,
		f"""
logind = startLogind({sessions!r})


def found(**variables):
	for name in ("XDG_SESSION_ID", "XDG_SEAT"):
		os.environ.pop(name, None)
	os.environ.update(variables)
	session = gdm._findSession()
	return None if session is None else session.get_object_path().rsplit("/", 1)[-1]


try:
	result = {{
		# On seat0 two greeters are this user's, and only the active one is taken.
		"seat0": found(XDG_SEAT="seat0"),
		# The session GDM named is taken even while it is not the active one.
		"named": found(XDG_SESSION_ID="idle"),
		"namedElsewhere": found(XDG_SESSION_ID="other"),
		# With no seat named, two active greeters are left, and neither is guessed at.
		"anySeat": found(),
	}}
finally:
	stopServices()
""",
	)
	done.assertClean()
	assert done.value == {"seat0": "greeter", "named": "idle", "namedElsewhere": None, "anySeat": None}


def test_theReaderRunsOnlyWhileTheGreeterIsActiveAndComesBackAfterACrash(tmp_path: Path):
	done = _run(
		tmp_path,
		f"""
import signal

READER = {READER!r}
log = work / "reader.log"
log.touch()
enabled = work / "enabled"
enabled.touch()
gdm.gdmAutostart._FLAG = str(enabled)
os.environ["XDG_SEAT"] = "seat0"
logind = startLogind({[_session("greeter")]!r})
supervisor = gdm.Supervisor(gdm._findSession(), [sys.executable, "-I", "-c", READER, str(log)])
steps = []


def lines():
	return log.read_text().split()


def step(name, condition):
	waitFor(condition)
	steps.append(name)


def drive():
	try:
		step("started", lambda: lines().count("start") == 1)
		tell(logind, "active greeter false")
		step("stopped when switched away", lambda: lines().count("stop") == 1)
		tell(logind, "active greeter true")
		# Started again once the wait after the last reader ended is over.
		step("started again", lambda: lines().count("start") == 2)
		os.kill(int(lines()[-1]), signal.SIGKILL)
		step("restarted after a crash", lambda: lines().count("start") == 3)
		enabled.unlink()
		tell(logind, "active greeter true")
		step("stopped once disabled", lambda: lines().count("stop") == 2)
		enabled.touch()
		tell(logind, "active greeter true")
		step("started once enabled", lambda: lines().count("start") == 4)
	finally:
		# The greeter session ends, and logind's name with it.
		logind.stdin.close()
		logind.wait(5)


driver = threading.Thread(target=drive)
driver.start()
began = time.monotonic()
supervisor.run()
driver.join()
stopServices()
result = {{"steps": steps, "log": lines(), "left": supervisor.reader is None, "seconds": time.monotonic() - began}}
""",
	)
	done.assertClean()
	assert done.value["steps"] == [
		"started",
		"stopped when switched away",
		"started again",
		"restarted after a crash",
		"stopped once disabled",
		"started once enabled",
	]
	# The last reader was asked to stop as the session ended, and the supervisor returned after it.
	words = done.value["log"]
	assert words[-2] == "stop" and words.count("start") == 4, words
	assert done.value["left"]


def test_theSupervisorAnswersGnomeSessionManagerAndStopsWhenAskedTo(tmp_path: Path):
	done = _run(
		tmp_path,
		f"""
os.environ["XDG_SEAT"] = "seat0"
os.environ["DESKTOP_AUTOSTART_ID"] = "startup-1"
gdm.gdmAutostart._FLAG = str(work / "not-enabled")
logind = startLogind({[_session("greeter")]!r})
manager = service("manager")
supervisor = gdm.Supervisor(gdm._findSession(), ["/bin/false"])
asked = {{}}


def ours():
	# Other programs in the rig's session, such as the accessibility bus's launcher, register too.
	return [call for call in tell(manager, "calls") if call[1] == "linda-gdm.desktop"]


def drive():
	try:
		waitFor(lambda: len(ours()) == 1)
		# The supervisor listens for its client's signals only once its registration has come back, so
		# the first signal is sent until it is answered.
		for _attempt in range(50):
			tell(manager, "signal QueryEndSession linda-gdm.desktop")
			time.sleep(0.2)
			if len(ours()) > 1:
				break
		answered = len(ours())
		tell(manager, "signal EndSession linda-gdm.desktop")
		waitFor(lambda: len(ours()) > answered)
		tell(manager, "signal Stop linda-gdm.desktop")
	finally:
		asked["calls"] = ours()


driver = threading.Thread(target=drive)
driver.start()
supervisor.run()
driver.join()
stopServices()
result = {{"calls": asked["calls"], "startupId": os.environ.get("DESKTOP_AUTOSTART_ID"), "reader": supervisor.reader}}
""",
	)
	done.assertClean()
	registered, *answers = done.value.pop("calls")
	assert registered == ["RegisterClient", "linda-gdm.desktop", "startup-1"]
	# Every question about ending the session is answered yes, so that the greeter never holds it up.
	assert len(answers) >= 2, answers
	assert all(answer == ["EndSessionResponse", "linda-gdm.desktop", True, ""] for answer in answers), answers
	assert done.value == {
		# Taken out of the environment, so that the reader does not register as this client too.
		"startupId": None,
		"reader": None,
	}


def test_oneSupervisorPerGreeterInAPrivateRuntimeDirectory(tmp_path: Path):
	done = _run(
		tmp_path,
		"""
import fcntl

runtime = work / "runtime"
runtime.mkdir(mode=0o700)
os.environ["XDG_SEAT"] = "seat0"
made = []


class Recorded:
	def __init__(self, session, command):
		made.append([session.get_object_path().rsplit("/", 1)[-1], command, os.environ["XDG_SESSION_CLASS"]])

	def run(self):
		pass


gdm.Supervisor = Recorded


def exitMessage(directory):
	if directory is None:
		os.environ.pop("XDG_RUNTIME_DIR", None)
	else:
		os.environ["XDG_RUNTIME_DIR"] = directory
	try:
		gdm.main()
	except SystemExit as exit:
		return str(exit.code)


result = {}
logind = startLogind(SESSIONS)
try:
	result["unset"] = exitMessage(None)
	result["relative"] = exitMessage("runtime")
	shared = work / "shared"
	shared.mkdir(mode=0o750)
	shared.chmod(0o750)
	result["shared"] = exitMessage(str(shared))
	with open(runtime / "linda-gdm-greeter.lock", "a") as lock:
		fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
		result["whileHeld"] = exitMessage(str(runtime))
		result["madeWhileHeld"] = len(made)
	result["free"] = exitMessage(str(runtime))
	result["made"] = made
finally:
	stopServices()
""".replace("SESSIONS", repr([_session("greeter")])),
	)
	done.assertClean()
	assert (
		done.value["unset"]
		== done.value["relative"]
		== "LNVDA GDM: the greeter has no absolute XDG_RUNTIME_DIR"
	)
	assert done.value["shared"] == "LNVDA GDM: the greeter has no private runtime directory"
	# Another supervisor of the same greeter holds the lock, so this one leaves without a reader.
	assert done.value["whileHeld"] is None and done.value["madeWhileHeld"] == 0
	assert done.value["free"] is None
	(made,) = done.value["made"]
	assert made[0] == "greeter" and made[2] == "greeter"
	assert made[1][:4] == ["/usr/bin/python3", "-ISB", "/usr/lib/linda-gdm/launch.py", "--reader"]
	assert json.loads(made[1][4]) > 0
