"""The ALSA sink, through the real libasound, to PCMs an ALSA configuration of the test's own defines.

ALSA_CONFIG_PATH names that configuration alone, so that no sound card and no sound server is
needed: its PCMs are the file plugin, which writes what it is given to a file, in front of the null
plugin, which takes every frame at once. What the screen reader played is then compared, byte for
byte, with what it was given. tests/unit/test_linuxAlsaSink.py covers the device's states.
"""

import textwrap
from pathlib import Path

import harness

CONFIG = """
pcm.!default {{
	type file
	slave.pcm "nullpcm"
	file "{directory}/default.raw"
	format "raw"
}}
pcm.second {{
	type file
	slave.pcm "nullpcm"
	file "{directory}/second.raw"
	format "raw"
}}
pcm.nullpcm {{
	type null
}}
"""

PRELUDE = """
import array
import os

from linuxPlatform import audioOutput
from linuxPlatform.audioOutput import StreamFormat

sink = audioOutput.getSink()
assert sink.kind == "alsa", sink.kind
OUT = os.environ["TEST_ALSA_OUT"]


def play(deviceId, fmt, data, *, gain=1.0):
	sink.setGain(gain)
	stream = sink.openStream(deviceId, fmt, lambda: None)
	try:
		stream.write(data)
		stream.start()
		return stream.playedFrames(), stream.bufferedFrames()
	finally:
		stream.close()


def heard(name):
	with open(os.path.join(OUT, name + ".raw"), "rb") as f:
		return f.read()
"""


def runAlsaChild(
	tmpPath: Path, code: str, config: str, *, ignoring: tuple[str, ...] = ()
) -> harness.ChildResult:
	"""Run code with the ALSA sink on config's PCMs, and hold it clean apart from loading libasound,
	which is all the audio it may touch: the file and null plugins open no device."""
	out = tmpPath / "out"
	out.mkdir()
	conf = tmpPath / "asound.conf"
	conf.write_text(config.format(directory=out))
	done = harness.runChild(
		tmpPath,
		PRELUDE + textwrap.dedent(code),
		prepare="bootstrap",
		env={"LINDA_AUDIO_SINK": "alsa", "ALSA_CONFIG_PATH": str(conf), "TEST_ALSA_OUT": str(out)},
	)
	done.assertClean(ignoring={"audio", *ignoring})
	unexpected = [what for what in done.audio if not (what.startswith("loaded ") and "libasound" in what)]
	assert not unexpected, unexpected
	return done


def test_alsaSinkPlaysWhatItIsGivenToTheDefaultAndToANamedPcm(tmp_path: Path):
	"""A stream plays every frame to the PCM it opened, the default for an empty identifier or one
	ALSA has no PCM by, with the process gain applied, and counts it as played and delivered."""
	done = runAlsaChild(
		tmp_path,
		"""
		mono = StreamFormat(1, 1, 22050, 16)
		tone = array.array("h", [(i * 37) % 2000 - 1000 for i in range(2205)]).tobytes()
		first = play("", mono, tone)
		second = play("second", mono, tone, gain=0.5)
		third = play("alsa_output.pci-0000_00_1f.3.analog-stereo", mono, tone)
		halved = array.array("h", [round(s * 0.5) for s in array.array("h", tone)]).tobytes()
		result = {
			"first": first,
			"second": second,
			"third": third,
			"default": heard("default") == tone,
			"named": heard("second") == halved,
			"delivered": sink.deliveredFrames(),
		}
		""",
		CONFIG,
		# ALSA says on standard error that it has no PCM by the PipeWire node's name.
		ignoring=("stderr",),
	)
	assert done.value == {
		"first": [2205, 0],
		"second": [2205, 0],
		"third": [2205, 0],
		"default": True,
		"named": True,
		"delivered": 3 * 2205,
	}, done.value


def test_alsaSinkTakesEveryFormatNvdaPlays(tmp_path: Path):
	"""Each format nvwave can ask for opens, through the plug layer ALSA puts in front of the file
	plugin where the format needs it, and plays all of its frames."""
	done = runAlsaChild(
		tmp_path,
		"""
		played = {}
		for tag, channels, rate, bits in (
			(1, 1, 22050, 8),
			(1, 2, 44100, 16),
			(1, 1, 16000, 24),
			(1, 2, 48000, 32),
			(3, 1, 22050, 32),
			(3, 2, 44100, 64),
		):
			fmt = StreamFormat(tag, channels, rate, bits)
			data = bytes(fmt.blockAlign * rate // 10)
			played[f"{tag}/{channels}/{rate}/{bits}"] = play("", fmt, data)[0] == rate // 10
		result = played
		""",
		CONFIG,
	)
	assert all(done.value.values()), done.value


def test_alsaSinkWithNoDefaultPcmHasNoDevice(tmp_path: Path):
	"""A system whose ALSA has no default PCM, as one with no sound card, is a sink with no device,
	which nvwave takes as having no audio, rather than an error."""
	done = runAlsaChild(
		tmp_path,
		"""
		try:
			sink.openStream("", StreamFormat(1, 1, 22050, 16), lambda: None)
			result = None
		except audioOutput.NoDevice as e:
			result = type(e).__name__
		""",
		"pcm.nothing {{ type null }}\n",
		# ALSA says on standard error that it has no default PCM, as it would on such a system.
		ignoring=("stderr",),
	)
	assert done.value == "NoDevice", done.value
