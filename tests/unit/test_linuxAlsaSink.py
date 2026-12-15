"""Linda's own unit tests for the ALSA sink, against a stand-in for libasound.

The stand-in keeps a device's state as ALSA does: it holds frames until they are played, plays only
while running, runs dry into an underrun, and loses what it holds when dropped. Each test plays the
device by hand, so that nothing waits on a clock. tests/linux/test_alsaSink.py plays through the
real libasound.
"""

import array
import ctypes
import errno
import threading
import unittest

from linuxPlatform.audioOutput import (
	WAVE_FORMAT_IEEE_FLOAT,
	WAVE_FORMAT_PCM,
	NoDevice,
	StreamFormat,
	StreamLost,
)
from linuxPlatform.audioOutput import alsaSink as alsa

BOUNDARY = 1 << 62


class FakeDevice:
	def __init__(self, name: str, capacity: int, blockAlign: int, canPause: bool) -> None:
		self.name = name
		self.capacity = capacity
		self.blockAlign = blockAlign
		self.canPause = canPause
		self.state = alsa.SND_PCM_STATE_OPEN
		self.queued = bytearray()
		self.heard = bytearray()
		self.params: tuple = ()
		self.startThreshold: int | None = None
		self.closed = False

	def queuedFrames(self) -> int:
		return len(self.queued) // self.blockAlign

	def play(self, frames: int) -> None:
		if self.state != alsa.SND_PCM_STATE_RUNNING:
			return
		take = min(frames, self.queuedFrames()) * self.blockAlign
		self.heard += self.queued[:take]
		del self.queued[:take]
		if not self.queued:
			self.state = alsa.SND_PCM_STATE_XRUN


class FakeAlsa:
	"""The functions of libasound the sink calls, with ALSA's return conventions."""

	def __init__(self, names=("default",), capacity: int = 1_000_000, canPause: bool = True) -> None:
		self.names = set(names)
		self.capacity = capacity
		self.canPause = canPause
		self.devices: list[FakeDevice] = []
		self._handles: dict[int, FakeDevice] = {}

	def _device(self, handle) -> FakeDevice:
		return self._handles[handle.value if isinstance(handle, ctypes.c_void_p) else handle]

	def snd_pcm_open(self, ref, name, stream, mode):
		assert stream == alsa.SND_PCM_STREAM_PLAYBACK and mode == alsa.SND_PCM_NONBLOCK
		name = name.decode()
		if name not in self.names:
			return -errno.ENOENT
		device = FakeDevice(name, self.capacity, 0, self.canPause)
		self.devices.append(device)
		key = 0x1000 + len(self.devices)
		self._handles[key] = device
		ref._obj.value = key
		return 0

	def snd_pcm_close(self, handle):
		self._device(handle).closed = True
		return 0

	def snd_pcm_set_params(self, handle, fmt, access, channels, rate, resample, latency):
		device = self._device(handle)
		widths = {
			alsa.SND_PCM_FORMAT_U8: 1,
			alsa.SND_PCM_FORMAT_S16_LE: 2,
			alsa.SND_PCM_FORMAT_S24_3LE: 3,
			alsa.SND_PCM_FORMAT_S32_LE: 4,
			alsa.SND_PCM_FORMAT_FLOAT_LE: 4,
			alsa.SND_PCM_FORMAT_FLOAT64_LE: 8,
		}
		device.blockAlign = widths[fmt] * channels
		device.params = (fmt, access, channels, rate, resample, latency)
		device.state = alsa.SND_PCM_STATE_PREPARED
		return 0

	def snd_pcm_get_params(self, handle, bufferRef, periodRef):
		device = self._device(handle)
		rate, latency = device.params[3], device.params[5]
		bufferRef._obj.value = rate * latency // 1_000_000
		periodRef._obj.value = bufferRef._obj.value // 4
		return 0

	def snd_pcm_sw_params_malloc(self, ref):
		ref._obj.value = 0x77
		return 0

	def snd_pcm_sw_params_free(self, params):
		pass

	def snd_pcm_sw_params_current(self, handle, params):
		return 0

	def snd_pcm_sw_params_get_boundary(self, params, ref):
		ref._obj.value = BOUNDARY
		return 0

	def snd_pcm_sw_params_set_start_threshold(self, handle, params, threshold):
		value = threshold.value if isinstance(threshold, ctypes.c_ulong) else threshold
		self._device(handle).startThreshold = value
		return 0

	def snd_pcm_sw_params(self, handle, params):
		return 0

	def snd_pcm_state(self, handle):
		return self._device(handle).state

	def snd_pcm_writei(self, handle, buffer, frames):
		device = self._device(handle)
		if device.state == alsa.SND_PCM_STATE_DISCONNECTED:
			return -errno.ENODEV
		if device.state == alsa.SND_PCM_STATE_XRUN:
			return -errno.EPIPE
		if device.state not in (alsa.SND_PCM_STATE_PREPARED, alsa.SND_PCM_STATE_RUNNING):
			return -errno.EBADFD
		room = device.capacity - device.queuedFrames()
		count = min(frames, room)
		if count == 0:
			return -errno.EAGAIN
		device.queued += bytes(buffer)[: count * device.blockAlign]
		return count

	def snd_pcm_avail(self, handle):
		device = self._device(handle)
		return device.capacity - device.queuedFrames()

	def snd_pcm_delay(self, handle, ref):
		device = self._device(handle)
		if device.state == alsa.SND_PCM_STATE_XRUN:
			return -errno.EPIPE
		ref._obj.value = device.queuedFrames()
		return 0

	def snd_pcm_start(self, handle):
		device = self._device(handle)
		if device.state != alsa.SND_PCM_STATE_PREPARED:
			return -errno.EBADFD
		device.state = alsa.SND_PCM_STATE_RUNNING
		return 0

	def snd_pcm_pause(self, handle, enable):
		device = self._device(handle)
		if not device.canPause:
			return -errno.ENOSYS
		if enable and device.state == alsa.SND_PCM_STATE_RUNNING:
			device.state = alsa.SND_PCM_STATE_PAUSED
		elif not enable and device.state == alsa.SND_PCM_STATE_PAUSED:
			device.state = alsa.SND_PCM_STATE_RUNNING
		else:
			return -errno.EBADFD
		return 0

	def snd_pcm_drop(self, handle):
		device = self._device(handle)
		device.queued.clear()
		device.state = alsa.SND_PCM_STATE_SETUP
		return 0

	def snd_pcm_prepare(self, handle):
		device = self._device(handle)
		device.queued.clear()
		device.state = alsa.SND_PCM_STATE_PREPARED
		return 0

	def snd_pcm_resume(self, handle):
		return -errno.ENOSYS

	def snd_strerror(self, code):
		return f"fake error {code}".encode()


MONO = StreamFormat(WAVE_FORMAT_PCM, 1, 1000, 16)


def frames(count: int, start: int = 1) -> bytes:
	return array.array("h", range(start, start + count)).tobytes()


class AlsaSinkTestCase(unittest.TestCase):
	def makeSink(self, **kwargs) -> tuple[alsa.AlsaSink, FakeAlsa]:
		lib = FakeAlsa(**kwargs)
		sink = alsa.AlsaSink.__new__(alsa.AlsaSink)
		sink.lib = lib
		sink.gain = 1.0
		sink._deliveredFrames = 0
		sink._lock = threading.Lock()
		return sink, lib

	def openStream(
		self, fmt: StreamFormat = MONO, **kwargs
	) -> tuple[alsa.AlsaStream, FakeDevice, alsa.AlsaSink]:
		sink, lib = self.makeSink(**kwargs)
		stream = sink.openStream("", fmt, lambda: None)
		self.addCleanup(stream.close)
		return stream, lib.devices[-1], sink


class TestOpening(AlsaSinkTestCase):
	def test_aStreamNeverStartsByItselfAndHoldsTheBuffer(self):
		stream, device, _sink = self.openStream()
		self.assertEqual(device.startThreshold, BOUNDARY)
		self.assertEqual(
			device.params,
			(
				alsa.SND_PCM_FORMAT_S16_LE,
				alsa.SND_PCM_ACCESS_RW_INTERLEAVED,
				1,
				1000,
				1,
				alsa.BUFFER_MS * 1000,
			),
		)
		self.assertEqual(stream.bufferFrames, 1000 * alsa.BUFFER_MS // 1000)

	def test_eachFormatIsGivenItsAlsaFormat(self):
		cases = {
			(WAVE_FORMAT_PCM, 8): alsa.SND_PCM_FORMAT_U8,
			(WAVE_FORMAT_PCM, 16): alsa.SND_PCM_FORMAT_S16_LE,
			(WAVE_FORMAT_PCM, 24): alsa.SND_PCM_FORMAT_S24_3LE,
			(WAVE_FORMAT_PCM, 32): alsa.SND_PCM_FORMAT_S32_LE,
			(WAVE_FORMAT_IEEE_FLOAT, 32): alsa.SND_PCM_FORMAT_FLOAT_LE,
			(WAVE_FORMAT_IEEE_FLOAT, 64): alsa.SND_PCM_FORMAT_FLOAT64_LE,
		}
		for (tag, bits), expected in cases.items():
			with self.subTest(tag=tag, bits=bits):
				_stream, device, _sink = self.openStream(StreamFormat(tag, 2, 22050, bits))
				self.assertEqual(device.params[0], expected)
				self.assertEqual(device.params[2:4], (2, 22050))

	def test_aFormatAlsaIsNotGivenFails(self):
		sink, lib = self.makeSink()
		with self.assertRaises(OSError) as caught:
			sink.openStream("", StreamFormat(2, 1, 22050, 4), lambda: None)
		self.assertEqual(caught.exception.errno, errno.EINVAL)
		self.assertEqual(lib.devices, [])

	def test_aNamedPcmIsOpenedAndAnUnknownOnePlaysToTheDefault(self):
		sink, lib = self.makeSink(names=("default", "plughw:1,0"))
		sink.openStream("plughw:1,0", MONO, lambda: None).close()
		sink.openStream("alsa_output.pci-0000_00_1f.3.analog-stereo", MONO, lambda: None).close()
		self.assertEqual([device.name for device in lib.devices], ["plughw:1,0", "default"])
		self.assertTrue(all(device.closed for device in lib.devices))

	def test_noDefaultPcmIsNoDevice(self):
		sink, _lib = self.makeSink(names=())
		with self.assertRaises(NoDevice) as caught:
			sink.openStream("", MONO, lambda: None)
		self.assertEqual(caught.exception.errno, errno.ENOENT)


class TestPlaying(AlsaSinkTestCase):
	def test_framesWrittenBeforeStartWaitUntilStart(self):
		stream, device, sink = self.openStream()
		data = frames(100)
		stream.write(data)
		device.play(100)
		self.assertEqual(device.state, alsa.SND_PCM_STATE_PREPARED)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (0, 100))
		stream.start()
		self.assertEqual(device.state, alsa.SND_PCM_STATE_RUNNING)
		device.play(40)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (40, 60))
		device.play(60)
		self.assertEqual(device.state, alsa.SND_PCM_STATE_XRUN)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (100, 0))
		self.assertEqual(bytes(device.heard), data)
		self.assertEqual(sink.deliveredFrames(), 100)

	def test_aWriteAfterTheDeviceRanDryPlaysAtOnce(self):
		stream, device, _sink = self.openStream()
		stream.write(frames(100))
		stream.start()
		device.play(100)
		stream.write(frames(50, 101))
		self.assertEqual(device.state, alsa.SND_PCM_STATE_RUNNING)
		self.assertEqual(stream.playedFrames(), 100)
		device.play(50)
		self.assertEqual(stream.playedFrames(), 150)
		self.assertEqual(bytes(device.heard), frames(150))

	def test_aFullDeviceKeepsTheRestUntilItHasRoom(self):
		stream, device, _sink = self.openStream(capacity=50)
		data = frames(80)
		stream.write(data)
		self.assertEqual(device.queuedFrames(), 50)
		self.assertEqual(stream.bufferedFrames(), 80)
		stream.start()
		device.play(50)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (50, 30))
		device.play(30)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (80, 0))
		self.assertEqual(bytes(device.heard), data)

	def test_playedFramesNeverRunBackwards(self):
		stream, device, _sink = self.openStream()
		stream.write(frames(100))
		stream.start()
		device.play(60)
		self.assertEqual(stream.playedFrames(), 60)
		# A device can say it holds more than it did a moment ago, as after a rewind of its pointer.
		device.queued += bytes(40 * device.blockAlign)
		self.assertEqual(stream.playedFrames(), 60)

	def test_gainAndChannelVolumeScaleWhatIsWritten(self):
		stream, device, sink = self.openStream(StreamFormat(WAVE_FORMAT_PCM, 2, 1000, 16))
		sink.setGain(0.5)
		stream.setChannelVolume(1, 0.5)
		stream.write(array.array("h", [1000, 1000]).tobytes())
		self.assertEqual(array.array("h", bytes(device.queued)).tolist(), [500, 250])
		with self.assertRaises(ValueError):
			sink.setGain(1.5)
		with self.assertRaises(OSError):
			stream.setChannelVolume(2, 1.0)


class TestStopping(AlsaSinkTestCase):
	def test_stopPausesAndKeepsThePosition(self):
		stream, device, _sink = self.openStream()
		data = frames(100)
		stream.write(data)
		stream.start()
		device.play(30)
		stream.stop()
		self.assertEqual(device.state, alsa.SND_PCM_STATE_PAUSED)
		device.play(50)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (30, 70))
		stream.start()
		self.assertEqual(device.state, alsa.SND_PCM_STATE_RUNNING)
		device.play(70)
		self.assertEqual(stream.playedFrames(), 100)
		self.assertEqual(bytes(device.heard), data)

	def test_aDeviceThatCannotPauseIsGivenWhatItHadNotPlayedAgain(self):
		stream, device, _sink = self.openStream(canPause=False)
		data = frames(100)
		stream.write(data)
		stream.start()
		device.play(30)
		stream.stop()
		self.assertEqual(device.state, alsa.SND_PCM_STATE_PREPARED)
		self.assertEqual(device.queuedFrames(), 0)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (30, 70))
		stream.start()
		device.play(70)
		self.assertEqual(stream.playedFrames(), 100)
		self.assertEqual(bytes(device.heard), data)

	def test_abortSilencesUntilReset(self):
		stream, device, _sink = self.openStream()
		stream.write(frames(100))
		stream.start()
		device.play(10)
		stream.abort()
		self.assertEqual(device.queuedFrames(), 0)
		stream.write(frames(20))
		stream.start()
		device.play(20)
		self.assertEqual(len(device.heard) // device.blockAlign, 10)
		self.assertEqual(stream.playedFrames(), 10)
		stream.stop()
		stream.reset()
		self.assertEqual(device.state, alsa.SND_PCM_STATE_PREPARED)
		self.assertEqual((stream.playedFrames(), stream.bufferedFrames()), (0, 0))
		stream.write(frames(5, 500))
		stream.start()
		device.play(5)
		self.assertEqual(stream.playedFrames(), 5)
		self.assertEqual(bytes(device.heard[-5 * device.blockAlign :]), frames(5, 500))

	def test_aDeviceThatGoesAwayLosesTheStream(self):
		stream, device, _sink = self.openStream()
		stream.write(frames(10))
		stream.start()
		device.state = alsa.SND_PCM_STATE_DISCONNECTED
		with self.assertRaises(StreamLost):
			stream.write(frames(10))
		with self.assertRaises(StreamLost):
			stream.playedFrames()

	def test_closeReleasesTheDeviceAndStaysClosed(self):
		stream, device, _sink = self.openStream()
		stream.close()
		stream.close()
		self.assertTrue(device.closed)
		with self.assertRaises(OSError):
			stream.write(frames(1))
		stream.stop()
		stream.abort()
