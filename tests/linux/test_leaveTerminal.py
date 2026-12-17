"""A copy started from a terminal moves out of it, so that closing the terminal leaves it running."""

import json
import os
import pty
import subprocess
import sys
import time
from pathlib import Path

import harness

#: Stands in for the launcher from the point where it leaves the terminal. The copy that goes on writes
#: what it found to the report, once it is up or as it fails.
CHILD = """
import json
import os
import sys

sys.path.insert(0, sys.argv[1])
import linda

mode, report = sys.argv[2], sys.argv[3]
detached = linda._leaveTerminal("/run/linda.log")
if detached is None:
	print("stayed in the terminal", flush=True)
	sys.exit(0)
found = {"pid": os.getpid(), "leader": os.getsid(0) == os.getpid()}
if mode == "fail":
	with open(report, "w") as f:
		json.dump(found, f)
	print("linda: cannot start", file=sys.stderr, flush=True)
	sys.exit(3)
print("starting", flush=True)
detached()
found["terminalFds"] = [fd for fd in (0, 1, 2) if os.isatty(fd)]
try:
	os.close(os.open("/dev/tty", os.O_RDWR))
	found["controllingTerminal"] = True
except OSError:
	found["controllingTerminal"] = False
with open(report, "w") as f:
	json.dump(found, f)
"""


def _runInTerminal(
	tmp_path: Path, mode: str, env: dict[str, str] | None = None
) -> tuple[int, str, dict | None]:
	"""Runs the child in a new terminal, as a shell there would, and returns its exit code, what the
	terminal showed and the report of the copy that went on, if it wrote one."""
	report = tmp_path / "report.json"
	argv = [sys.executable, "-I", "-c", CHILD, str(harness.SOURCE), mode, str(report)]
	childEnv = {**os.environ, **(env or {})}
	pid, master = pty.fork()
	if pid == 0:
		os.execve(argv[0], argv, childEnv)
	shown = b""
	while True:
		try:
			chunk = os.read(master, 4096)
		except OSError:
			# EIO once every process holding the terminal has closed it.
			break
		if not chunk:
			break
		shown += chunk
	_, status = os.waitpid(pid, 0)
	os.close(master)
	deadline = time.monotonic() + 10
	while not report.exists() and time.monotonic() < deadline:
		time.sleep(0.05)
	found = json.loads(report.read_text()) if report.exists() else None
	return os.waitstatus_to_exitcode(status), shown.decode(errors="replace"), found


def test_aCopyStartedFromATerminalGoesOnInASessionOfItsOwn(tmp_path: Path):
	"""The command exits once the screen reader is up, which then holds no terminal at all."""
	code, shown, found = _runInTerminal(tmp_path, "up")
	assert code == 0, shown
	assert "starting" in shown, shown
	assert "running in the background" in shown and "/run/linda.log" in shown, shown
	assert found is not None, shown
	assert found["leader"], found
	assert found["terminalFds"] == [], found
	assert not found["controllingTerminal"], found


def test_aCopyThatFailsToStartShowsWhyAndGivesItsExitCode(tmp_path: Path):
	"""What goes wrong before the screen reader is up is still seen in the terminal."""
	code, shown, found = _runInTerminal(tmp_path, "fail")
	assert code == 3, shown
	assert "linda: cannot start" in shown, shown
	assert "background" not in shown, shown
	assert found is not None and found["leader"], found


def test_theVariableKeepsTheCopyInTheTerminal(tmp_path: Path):
	code, shown, found = _runInTerminal(tmp_path, "up", {"LINDA_FOREGROUND": "1"})
	assert code == 0, shown
	assert "stayed in the terminal" in shown, shown
	assert found is None


def test_aCopyStartedWithoutATerminalStaysAsItIs(tmp_path: Path):
	"""As from a desktop's autostart or a session manager, which wait on the process they started."""
	report = tmp_path / "report.json"
	done = subprocess.run(
		[sys.executable, "-I", "-c", CHILD, str(harness.SOURCE), "up", str(report)],
		stdin=subprocess.DEVNULL,
		capture_output=True,
		text=True,
		timeout=30,
		check=False,
	)
	assert done.returncode == 0, done.stderr
	assert done.stdout == "stayed in the terminal\n", done
	assert not report.exists()
