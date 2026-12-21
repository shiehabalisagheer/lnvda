"""Audio ducking: other programs lowered through the sound server, and put back, in NVDA's three modes.

Runs in tests/linux/rig against a private PulseAudio daemon. Another program plays silence with pacat
from the test process; the child is LNVDA, which may start programs of its own.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import harness
import pytest
from pulseFixture import PulseFixture, assertCleanThroughPulse

FULL = 0x10000

PRELUDE = """
import json
import os
import subprocess
import time

import NVDAHelper  # noqa: F401
import audioDucking
import config
import nvwave
from audioDucking import AudioDuckingMode
from linuxPlatform import streamDucking

nvwave.initialize()
PACTL = os.environ["TEST_PACTL"]
PACAT = os.environ["TEST_PACAT"]
OTHER = int(os.environ["TEST_OTHER_PID"])


def volumes():
	listed = subprocess.run([PACTL, "-f", "json", "list", "sink-inputs"], capture_output=True, check=True, text=True)
	found = {}
	for entry in json.loads(listed.stdout):
		pid = int(entry["properties"].get("application.process.id", 0))
		found[pid] = [channel["value"] for channel in entry["volume"].values()]
	return found


def waitFor(pid, check, what, timeout=5):
	end = time.monotonic() + timeout
	while True:
		now = volumes().get(pid)
		if now is not None and check(now):
			return now
		if time.monotonic() > end:
			raise AssertionError(f"{what}: {now}")
		time.sleep(0.02)


def lowered(volume):
	return all(v < 0.7 * 0x10000 for v in volume)


def full(volume):
	return all(abs(v - 0x10000) <= 0x10000 // 100 for v in volume)


def play():
	return subprocess.Popen([PACAT, "--playback", "--raw"], stdin=open("/dev/zero", "rb"), stdout=subprocess.DEVNULL)
"""


@pytest.fixture
def other(pulse: PulseFixture) -> Iterator[subprocess.Popen]:
	"""Another program, playing silence for as long as the test runs."""
	pacat = harness.findAudioTool("pacat")
	if pacat is None or harness.findAudioTool("pactl") is None:
		pytest.skip("pacat and pactl were not found on PATH or LINDA_RIG_AUDIO_PATH")
	process = subprocess.Popen(
		[pacat, "--playback", "--raw"],
		stdin=open("/dev/zero", "rb"),  # noqa: SIM115
		stdout=subprocess.DEVNULL,
		env={**os.environ, "PULSE_SERVER": f"unix:{pulse.socket}"},
	)
	yield process
	process.kill()
	process.wait(5)


def _run(tmp_path: Path, pulse: PulseFixture, other: subprocess.Popen, code: str) -> harness.ChildResult:
	env = pulse.childEnv(
		TEST_PACTL=harness.findAudioTool("pactl"),
		TEST_PACAT=harness.findAudioTool("pacat"),
		TEST_OTHER_PID=str(other.pid),
		XDG_RUNTIME_DIR=str(tmp_path / "runtime"),
	)
	(tmp_path / "runtime").mkdir(mode=0o700, exist_ok=True)
	done = harness.runChild(tmp_path, PRELUDE + code, env=env, timeout=60)
	assertCleanThroughPulse(done)
	return done


def test_volumesAndOwnProcesses(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
import os
import subprocess
from linuxPlatform import streamDucking

FULL = 0x10000
child = subprocess.Popen(["sleep", "30"])
result = [
	streamDucking.duckedVolume((FULL, FULL // 2)) == (round(FULL * 0.2 ** (1 / 3)), round(FULL / 2 * 0.2 ** (1 / 3))),
	streamDucking.sameVolume((FULL, FULL), (FULL - 300, FULL + 300)),
	streamDucking.sameVolume((FULL, FULL), (FULL, FULL - 2000)),
	streamDucking.sameVolume((FULL,), (FULL, FULL)),
	streamDucking.isOwnProcess(os.getpid()),
	streamDucking.isOwnProcess(child.pid),
	streamDucking.isOwnProcess(os.getppid()),
	streamDucking.isOwnProcess(None),
	streamDucking.isOwnProcess(2**22 + 12345),
]
child.kill()
child.wait(5)
""",
	)
	done.assertClean()
	assert done.value == [True, True, False, False, True, True, False, False, False]


def test_theThreeModes(pulse: PulseFixture, other: subprocess.Popen, tmp_path: Path):
	"""Always duck lowers other programs at once and keeps them low; when outputting lowers them only
	while LNVDA plays; no ducking leaves them alone. LNVDA's own sound, and its own programs', never
	drop."""
	code = """
own = play()
waitFor(OTHER, full, "the other program plays")
waitFor(own.pid, full, "LNVDA's own program plays")
audioDucking.initialize()
result = {"supported": audioDucking.isAudioDuckingSupported()}

audioDucking.setAudioDuckingMode(AudioDuckingMode.ALWAYS)
result["always"] = waitFor(OTHER, lowered, "lowered when always ducking")
result["ownAlways"] = volumes()[own.pid]

# A program that starts while ducked, and is not LNVDA's: sh leaves it to another parent.
started = subprocess.run(["sh", "-c", f"{PACAT} --playback --raw </dev/zero >/dev/null 2>&1 & echo $!"], capture_output=True, text=True, check=True)
late = int(started.stdout)
result["late"] = waitFor(late, lowered, "a program that started while ducked")

audioDucking.setAudioDuckingMode(AudioDuckingMode.NONE)
result["none"] = waitFor(OTHER, full, "put back when ducking is off")
result["lateNone"] = waitFor(late, full, "the late program put back")

audioDucking.setAudioDuckingMode(AudioDuckingMode.OUTPUTTING)
time.sleep(0.3)
result["outputtingIdle"] = volumes()[OTHER]
player = nvwave.WavePlayer(1, 22050, 16, purpose=nvwave.AudioPurpose.SPEECH)
player.feed(bytes(22050 * 2))
result["outputtingSpeaking"] = waitFor(OTHER, lowered, "lowered while speaking")
result["ownWhileSpeaking"] = volumes()[os.getpid()]
player.idle()
result["outputtingAfter"] = waitFor(OTHER, full, "put back after speaking")
player.close()

audioDucking.terminate()
for p in (own.pid, late):
	os.kill(p, 9)
own.wait(5)
"""
	result = _run(tmp_path, pulse, other, code).value
	assert result["supported"]
	assert all(v < 0.7 * FULL for v in result["always"])
	assert result["ownAlways"] == [FULL, FULL]
	assert all(v < 0.7 * FULL for v in result["late"])
	assert result["outputtingIdle"] == [FULL, FULL]
	assert all(v < 0.7 * FULL for v in result["outputtingSpeaking"])
	assert result["ownWhileSpeaking"] == [FULL]
	assert not (tmp_path / "runtime" / "lnvda-ducked-streams.json").exists()


def test_aVolumeSomeoneChangesIsLeftAlone(pulse: PulseFixture, other: subprocess.Popen, tmp_path: Path):
	code = """
waitFor(OTHER, full, "the other program plays")
audioDucking.initialize()
audioDucking.setAudioDuckingMode(AudioDuckingMode.ALWAYS)
waitFor(OTHER, lowered, "lowered")
subprocess.run([PACTL, "set-sink-input-volume", str([i for i in json.loads(subprocess.run([PACTL, "-f", "json", "list", "sink-inputs"], capture_output=True, text=True).stdout) if int(i["properties"]["application.process.id"]) == OTHER][0]["index"]), "50%"], check=True)
time.sleep(0.3)
audioDucking.setAudioDuckingMode(AudioDuckingMode.NONE)
time.sleep(0.5)
result = volumes()[OTHER]
audioDucking.terminate()
"""
	result = _run(tmp_path, pulse, other, code).value
	assert result == [FULL // 2, FULL // 2]


def test_whatAnEarlierRunLeftLoweredIsPutBack(pulse: PulseFixture, other: subprocess.Popen, tmp_path: Path):
	"""LNVDA stopped without putting a program back: the next start does."""
	code = """
waitFor(OTHER, full, "the other program plays")
first = streamDucking.StreamDucker()
first.setDucked(True)
waitFor(OTHER, lowered, "lowered")
kept = streamDucking._stateFile().read_text()
# As if LNVDA ended here: nothing is put back, the file stays.
first._lowered.clear()
first.close()
streamDucking._stateFile().write_text(kept)
result = {"kept": json.loads(kept), "before": volumes()[OTHER]}
second = streamDucking.StreamDucker()
result["after"] = waitFor(OTHER, full, "put back by the next start")
result["fileLeft"] = streamDucking._stateFile().exists()
second.close()
"""
	result = _run(tmp_path, pulse, other, code).value
	assert len(result["kept"]) == 1
	assert all(v < 0.7 * FULL for v in result["before"])
	assert not result["fileLeft"]


def test_noSoundServer(tmp_path: Path):
	"""No ducking where no sound server answers, and nothing tried while the mode ducks nothing."""
	code = """
import audioDucking
from audioDucking import AudioDuckingMode

audioDucking.initialize()
result = [audioDucking.isAudioDuckingSupported()]
audioDucking.setAudioDuckingMode(AudioDuckingMode.ALWAYS)
result += [audioDucking.isAudioDuckingSupported(), audioDucking._audioDuckingMode]
audioDucking.terminate()
"""
	done = harness.runChild(
		tmp_path,
		code,
		env={"PULSE_SERVER": f"unix:{tmp_path / 'nothing-here'}"},
	)
	assertCleanThroughPulse(done)
	# Nothing connects until a mode that ducks is chosen, and then the sound server is not there.
	assert done.value == [True, False, 0]


def test_splitVolumesAndMonoAsStereo(tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import streamDucking
from linuxPlatform.audioOutput import WAVE_FORMAT_PCM, StreamFormat, pcm

FULL = 0x10000
# Front left, front right, front centre and mono.
positions = (1, 2, 3, 0)
volume = (FULL, FULL, FULL, FULL)
mono16 = StreamFormat(formatTag=WAVE_FORMAT_PCM, channels=1, samplesPerSec=22050, bitsPerSample=16)
mono8 = StreamFormat(formatTag=WAVE_FORMAT_PCM, channels=1, samplesPerSec=22050, bitsPerSample=8)
result = [
	streamDucking.splitVolume(volume, positions, (0.0, 1.0)) == (0, FULL, FULL, FULL),
	streamDucking.splitVolume(volume, positions, (1.0, 0.0)) == (FULL, 0, FULL, FULL),
	streamDucking.splitVolume(volume, positions, (1.0, 1.0)) == volume,
	pcm.monoToStereo(mono16, bytes([1, 2, 3, 4])) == bytes([1, 2, 1, 2, 3, 4, 3, 4]),
	pcm.monoToStereo(mono8, bytes([7, 9])) == bytes([7, 7, 9, 9]),
]
""",
	)
	done.assertClean()
	assert done.value == [True, True, True, True, True]


def test_soundSplitPutsEachSideApart(pulse: PulseFixture, other: subprocess.Popen, tmp_path: Path):
	"""Sound split keeps other programs on one side through the sound server and LNVDA on the other
	through its own player, applies with ducking, and puts everything back when it is off."""
	code = """
import audio
import wasapi
from audio import SoundSplitState


def silentLeft(volume):
	return volume[0] < 0x100 and full(volume[1:])


def ownGains():
	return [list(p._streamVolumes()) for p in wasapi._players.values()]


def ownStreams():
	listed = subprocess.run([PACTL, "-f", "json", "list", "sink-inputs"], capture_output=True, check=True, text=True)
	return [
		[channel["value"] for channel in entry["volume"].values()]
		for entry in json.loads(listed.stdout)
		if int(entry["properties"].get("application.process.id", 0)) == os.getpid()
	]


def waitForOwn(check, what, timeout=5):
	end = time.monotonic() + timeout
	while not check(now := ownStreams()):
		if time.monotonic() > end:
			raise AssertionError(f"{what}: {now}")
		time.sleep(0.02)
	return now


waitFor(OTHER, full, "the other program plays")
audioDucking.initialize()
player = nvwave.WavePlayer(1, 22050, 16, purpose=nvwave.AudioPurpose.SPEECH)
player.feed(bytes(22050 * 2))
result = {"monoBefore": ownGains()}
audio._setSoundSplitState(SoundSplitState.NVDA_LEFT_APPS_RIGHT)
result["other"] = waitFor(OTHER, silentLeft, "the other program on the right")
# The player changes to stereo at its next feed once what it was playing has been heard.
result["ownWhilePlaying"] = ownGains()
player.idle()
player.feed(bytes(22050 * 2))
result["own"] = ownGains()
result["ownOnServer"] = waitForOwn(lambda streams: streams == [[0x10000, 0x10000]], "LNVDA's one stream, in stereo")

audioDucking.setAudioDuckingMode(AudioDuckingMode.ALWAYS)
result["ducked"] = waitFor(
	OTHER, lambda v: v[0] < 0x100 and 0x100 < v[1] < 0.7 * 0x10000, "ducked and on the right"
)
audioDucking.setAudioDuckingMode(AudioDuckingMode.NONE)
result["undocked"] = waitFor(OTHER, silentLeft, "on the right again once ducking is off")

audio._setSoundSplitState(SoundSplitState.NVDA_RIGHT_APPS_LEFT)
result["swapped"] = waitFor(OTHER, lambda v: full(v[:1]) and v[1] < 0x100, "the other program on the left")
result["ownSwapped"] = ownGains()

audio._setSoundSplitState(SoundSplitState.OFF)
result["off"] = waitFor(OTHER, full, "the other program on both sides again")
player.idle()
player.feed(bytes(22050 * 2))
result["ownOff"] = ownGains()
player.close()
audioDucking.terminate()
"""
	result = _run(tmp_path, pulse, other, code).value
	assert result["monoBefore"] == [[1.0]]
	assert result["ownWhilePlaying"] == [[1.0]]
	assert result["own"] == [[1.0, 0.0]]
	# LNVDA's own side is chosen in its player, not on the sound server.
	assert result["ownOnServer"] == [[FULL, FULL]]
	assert result["ownSwapped"] == [[0.0, 1.0]]
	# Back to mono once the split is off.
	assert result["ownOff"] == [[1.0]]
	assert not (tmp_path / "runtime" / "lnvda-ducked-streams.json").exists()
