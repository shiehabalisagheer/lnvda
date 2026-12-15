"""A sink that plays straight to ALSA, by way of libasound.so.2, with no sound server.

For systems that run neither PipeWire nor PulseAudio, as a minimal desktop or a text console with
only the kernel's sound drivers. Selected with LINDA_AUDIO_SINK=alsa, or taken up when the installed
PipeWire sink reaches no output and PulseAudio cannot be used either (see linuxPlatform.audioOutput).

A device is an ALSA PCM name, as "default", "plughw:0,0" or one an asoundrc defines; an empty
identifier, or one ALSA cannot open, plays to "default". The PCM is opened non-blocking with a
buffer of BUFFER_MS, and never starts by itself: start() starts it, so that frames written before
start wait, as WASAPI's do. Stopping pauses the PCM where it can, and otherwise drops what the device
holds and plays it again on the next start, so that the position is kept either way. Aborting drops
at once.
"""

import ctypes
import ctypes.util
import errno
import os
import platform
import threading
from collections.abc import Callable

from linuxPlatform import installSettings

from . import (
	BUFFER_MS,
	WAVE_FORMAT_IEEE_FLOAT,
	WAVE_FORMAT_PCM,
	NoDevice,
	Sink,
	SinkStream,
	StreamFormat,
	StreamLost,
	checkGain,
	pcm,
)

#: Names libasound.so.2 when the loader would not find it, as the dev shell does.
LIBRARY_VARIABLE = "LINDA_ALSA_LIB"
#: The PCM played to when no device is named.
DEFAULT_PCM = "default"

SND_PCM_STREAM_PLAYBACK = 0
SND_PCM_NONBLOCK = 1
SND_PCM_ACCESS_RW_INTERLEAVED = 3

SND_PCM_FORMAT_U8 = 1
SND_PCM_FORMAT_S16_LE = 2
SND_PCM_FORMAT_S32_LE = 10
SND_PCM_FORMAT_FLOAT_LE = 14
SND_PCM_FORMAT_FLOAT64_LE = 16
SND_PCM_FORMAT_S24_3LE = 32

SND_PCM_STATE_OPEN = 0
SND_PCM_STATE_SETUP = 1
SND_PCM_STATE_PREPARED = 2
SND_PCM_STATE_RUNNING = 3
SND_PCM_STATE_XRUN = 4
SND_PCM_STATE_DRAINING = 5
SND_PCM_STATE_PAUSED = 6
SND_PCM_STATE_SUSPENDED = 7
SND_PCM_STATE_DISCONNECTED = 8

#: The errors that mean the device is gone, rather than that it cannot take more for now.
_LOST_ERRNOS = frozenset({errno.ENODEV, errno.EBADFD, errno.ENXIO, errno.EIO, errno.ENOTTY})


def _toAlsaFormat(fmt: StreamFormat) -> int:
	if fmt.formatTag == WAVE_FORMAT_PCM:
		formats = {
			8: SND_PCM_FORMAT_U8,
			16: SND_PCM_FORMAT_S16_LE,
			24: SND_PCM_FORMAT_S24_3LE,
			32: SND_PCM_FORMAT_S32_LE,
		}
	elif fmt.formatTag == WAVE_FORMAT_IEEE_FLOAT:
		formats = {32: SND_PCM_FORMAT_FLOAT_LE, 64: SND_PCM_FORMAT_FLOAT64_LE}
	else:
		formats = {}
	try:
		return formats[fmt.bitsPerSample]
	except KeyError:
		raise OSError(errno.EINVAL, f"ALSA is given no format for {fmt}") from None


def _findLibasound() -> str:
	path = installSettings.get(LIBRARY_VARIABLE)
	if path and os.path.exists(path):
		return path
	found = ctypes.util.find_library("asound")
	if found:
		return found
	# Debian's multiarch directory is named for the machine, as x86_64-linux-gnu or aarch64-linux-gnu.
	multiarch = f"{platform.machine()}-linux-gnu"
	for candidate in (
		f"/usr/lib/{multiarch}/libasound.so.2",
		"/usr/lib64/libasound.so.2",
		"/usr/lib/libasound.so.2",
	):
		if os.path.exists(candidate):
			return candidate
	return "libasound.so.2"


def _loadLibrary() -> ctypes.CDLL:
	path = _findLibasound()
	try:
		lib = ctypes.CDLL(path)
	except OSError as e:
		raise OSError(errno.ENOENT, f"could not load the ALSA library ({path}): {e}") from e
	handle = ctypes.c_void_p
	uframes = ctypes.c_ulong
	sframes = ctypes.c_long
	signatures = {
		"snd_pcm_open": (ctypes.c_int, [ctypes.POINTER(handle), ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
		"snd_pcm_close": (ctypes.c_int, [handle]),
		"snd_pcm_set_params": (
			ctypes.c_int,
			[handle, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_int, ctypes.c_uint],
		),
		"snd_pcm_get_params": (ctypes.c_int, [handle, ctypes.POINTER(uframes), ctypes.POINTER(uframes)]),
		"snd_pcm_sw_params_malloc": (ctypes.c_int, [ctypes.POINTER(handle)]),
		"snd_pcm_sw_params_free": (None, [handle]),
		"snd_pcm_sw_params_current": (ctypes.c_int, [handle, handle]),
		"snd_pcm_sw_params_get_boundary": (ctypes.c_int, [handle, ctypes.POINTER(uframes)]),
		"snd_pcm_sw_params_set_start_threshold": (ctypes.c_int, [handle, handle, uframes]),
		"snd_pcm_sw_params": (ctypes.c_int, [handle, handle]),
		"snd_pcm_state": (ctypes.c_int, [handle]),
		"snd_pcm_writei": (sframes, [handle, ctypes.c_void_p, uframes]),
		"snd_pcm_avail": (sframes, [handle]),
		"snd_pcm_delay": (ctypes.c_int, [handle, ctypes.POINTER(sframes)]),
		"snd_pcm_start": (ctypes.c_int, [handle]),
		"snd_pcm_pause": (ctypes.c_int, [handle, ctypes.c_int]),
		"snd_pcm_drop": (ctypes.c_int, [handle]),
		"snd_pcm_prepare": (ctypes.c_int, [handle]),
		"snd_pcm_resume": (ctypes.c_int, [handle]),
		"snd_strerror": (ctypes.c_char_p, [ctypes.c_int]),
	}
	try:
		for name, (restype, argtypes) in signatures.items():
			function = getattr(lib, name)
			function.restype = restype
			function.argtypes = argtypes
	except AttributeError as e:
		raise OSError(errno.ENOENT, f"{path} is not a usable ALSA library: {e}") from e
	return lib


def _describe(lib, code: int) -> str:
	try:
		text = lib.snd_strerror(code)
	except Exception:  # noqa: BLE001
		text = None
	return text.decode(errors="replace") if text else f"error {code}"


class AlsaStream(SinkStream):
	"""One stream on an ALSA PCM of its own. ALSA mixes several only through dmix, which "default"
	brings on most systems.

	Frames are counted as played once the device no longer holds them: a PCM that ran dry holds
	none, and a running one holds what snd_pcm_delay says, never more than was written to it. The
	frames written to the device that may still be unplayed are kept, so that a device that cannot
	pause can be stopped by dropping them and given them again on the next start. Frames the device
	had no room for wait in a backlog, which counts as buffered.
	"""

	def __init__(
		self,
		sink: "AlsaSink",
		handle: ctypes.c_void_p,
		fmt: StreamFormat,
		wake: Callable[[], None],
		bufferFrames: int,
	) -> None:
		self._sink = sink
		self._lib = sink.lib
		self.handle = handle
		self.format = fmt
		self._wake = wake
		self.bufferFrames = bufferFrames
		self.volumes = [1.0] * fmt.channels
		self._closed = False
		self._isStarted = False
		self._isAborted = False
		self._written = 0
		self._playedHigh = 0
		#: Frames written to the device since it was last prepared, and the bytes of the latest of them,
		#: at most a buffer's worth, which are all it can still hold.
		self._sincePrepare = 0
		self._tail = bytearray()
		#: Bytes waiting for room in the device, oldest first.
		self._backlog = bytearray()

	def _check(self) -> ctypes.c_void_p:
		if self._closed or not self.handle:
			raise OSError(errno.EBADF, "the stream is closed")
		return self.handle

	def _lost(self, code: int, doing: str) -> StreamLost:
		return StreamLost(-code, f"ALSA could not {doing}: {_describe(self._lib, code)}")

	def _prepare(self, handle: ctypes.c_void_p) -> None:
		code = self._lib.snd_pcm_prepare(handle)
		if code < 0:
			raise self._lost(code, "prepare the device")
		self._sincePrepare = 0
		self._tail.clear()

	def _recover(self, handle: ctypes.c_void_p) -> int:
		"""Bring a device that ran dry, was suspended or was dropped back to prepared, and say its state."""
		state = self._lib.snd_pcm_state(handle)
		if state == SND_PCM_STATE_DISCONNECTED:
			raise StreamLost(errno.ENODEV, "the ALSA device was disconnected")
		if state == SND_PCM_STATE_SUSPENDED:
			if self._lib.snd_pcm_resume(handle) == 0:
				return self._lib.snd_pcm_state(handle)
			state = SND_PCM_STATE_XRUN
		if state in (SND_PCM_STATE_XRUN, SND_PCM_STATE_SETUP, SND_PCM_STATE_OPEN):
			self._prepare(handle)
			return SND_PCM_STATE_PREPARED
		return state

	def _inDevice(self, handle: ctypes.c_void_p) -> int:
		"""Frames the device holds that it has not played."""
		state = self._lib.snd_pcm_state(handle)
		if state in (SND_PCM_STATE_XRUN, SND_PCM_STATE_SETUP, SND_PCM_STATE_OPEN, SND_PCM_STATE_SUSPENDED):
			return 0
		if state == SND_PCM_STATE_DISCONNECTED:
			raise StreamLost(errno.ENODEV, "the ALSA device was disconnected")
		if state == SND_PCM_STATE_PREPARED:
			return self._sincePrepare
		delay = ctypes.c_long(0)
		code = self._lib.snd_pcm_delay(handle, ctypes.byref(delay))
		if code < 0:
			if -code == errno.EPIPE:
				return 0
			if -code in _LOST_ERRNOS:
				raise self._lost(code, "say how much it holds")
			return self._sincePrepare
		return max(0, min(self._sincePrepare, delay.value))

	def _pushToDevice(self, handle: ctypes.c_void_p) -> None:
		"""Write as much of the backlog as the device has room for, without blocking."""
		blockAlign = self.format.blockAlign
		while self._backlog:
			frames = len(self._backlog) // blockAlign
			buffer = (ctypes.c_char * len(self._backlog)).from_buffer(self._backlog)
			written = self._lib.snd_pcm_writei(handle, buffer, frames)
			del buffer
			if written == -errno.EAGAIN:
				return
			if written == -errno.EPIPE or written == -errno.ESTRPIPE:
				self._recover(handle)
				continue
			if written < 0:
				if -written in _LOST_ERRNOS:
					raise self._lost(written, "write to the device")
				raise OSError(-written, f"ALSA could not write: {_describe(self._lib, written)}")
			if written == 0:
				return
			chunk = bytes(self._backlog[: written * blockAlign])
			del self._backlog[: written * blockAlign]
			self._sincePrepare += written
			self._tail += chunk
			keep = self.bufferFrames * blockAlign
			if len(self._tail) > keep:
				del self._tail[: len(self._tail) - keep]
			self._sink._noteDelivered(written)

	def _startDevice(self, handle: ctypes.c_void_p) -> None:
		state = self._lib.snd_pcm_state(handle)
		if state == SND_PCM_STATE_PAUSED:
			code = self._lib.snd_pcm_pause(handle, 0)
			if code < 0:
				raise self._lost(code, "resume the device")
		elif state == SND_PCM_STATE_PREPARED and self._sincePrepare > 0:
			code = self._lib.snd_pcm_start(handle)
			if code < 0 and -code != errno.EBADFD:
				raise self._lost(code, "start the device")

	def write(self, data: bytes) -> None:
		handle = self._check()
		if self._isAborted:
			return
		frames = len(data) // self.format.blockAlign
		if frames == 0:
			return
		data = pcm.applyGain(
			self.format, data[: frames * self.format.blockAlign], [v * self._sink.gain for v in self.volumes]
		)
		self._recover(handle)
		if self._isAborted:
			return
		self._backlog += data
		self._written += frames
		self._pushToDevice(handle)
		if self._isStarted and not self._isAborted:
			self._startDevice(handle)

	def _update(self, handle: ctypes.c_void_p) -> int:
		if self._isAborted:
			return self._playedHigh
		if self._isStarted:
			self._pushToDevice(handle)
			self._startDevice(handle)
		unplayed = self._inDevice(handle) + len(self._backlog) // self.format.blockAlign
		self._playedHigh = min(self._written, max(self._playedHigh, self._written - unplayed))
		return self._playedHigh

	def bufferedFrames(self) -> int:
		handle = self._check()
		return self._written - self._update(handle)

	def playedFrames(self) -> int:
		if self._closed or not self.handle:
			return self._playedHigh
		return self._update(self.handle)

	def start(self) -> None:
		handle = self._check()
		if self._isAborted or self._isStarted:
			return
		self._isStarted = True
		self._recover(handle)
		self._pushToDevice(handle)
		self._startDevice(handle)

	def stop(self) -> None:
		self._isStarted = False
		handle = self.handle
		if not handle or self._closed:
			return
		lib = self._lib
		state = lib.snd_pcm_state(handle)
		if state != SND_PCM_STATE_RUNNING:
			return
		if lib.snd_pcm_pause(handle, 1) == 0:
			return
		# The device cannot pause: what it has not played is dropped now and written again on start.
		unplayed = self._inDevice(handle)
		blockAlign = self.format.blockAlign
		again = bytes(self._tail[len(self._tail) - unplayed * blockAlign :]) if unplayed else b""
		lib.snd_pcm_drop(handle)
		self._backlog[:0] = again
		self._sincePrepare = 0
		self._tail.clear()
		lib.snd_pcm_prepare(handle)

	def abort(self) -> None:
		self._isAborted = True
		self._isStarted = False
		handle = self.handle
		if handle and not self._closed:
			# The position is kept as stop keeps it: what the device played until now, and no more.
			try:
				unplayed = self._inDevice(handle) + len(self._backlog) // self.format.blockAlign
				self._playedHigh = min(self._written, max(self._playedHigh, self._written - unplayed))
			except OSError:
				pass
			self._lib.snd_pcm_drop(handle)

	def reset(self) -> None:
		handle = self._check()
		self._lib.snd_pcm_drop(handle)
		self._backlog.clear()
		self._prepare(handle)
		self._isAborted = False
		self._isStarted = False
		self._written = 0
		self._playedHigh = 0

	def setChannelVolume(self, channel: int, level: float) -> None:
		if not 0 <= channel < len(self.volumes):
			raise OSError(errno.EINVAL, f"invalid channel {channel}")
		self.volumes[channel] = level

	def close(self) -> None:
		if self._closed:
			return
		self._closed = True
		handle, self.handle = self.handle, None
		if handle:
			self._lib.snd_pcm_drop(handle)
			self._lib.snd_pcm_close(handle)


class AlsaSink(Sink):
	kind = "alsa"
	description = "ALSA, through libasound"

	def __init__(self) -> None:
		self.lib = _loadLibrary()
		self.gain = 1.0
		self._deliveredFrames = 0
		self._lock = threading.Lock()

	def openStream(self, deviceId: str, fmt: StreamFormat, wake: Callable[[], None]) -> SinkStream:
		if deviceId and deviceId != DEFAULT_PCM:
			try:
				return self._openStream(deviceId, fmt, wake)
			except OSError:
				# A name ALSA does not have, as a PipeWire node's kept in the configuration, plays to the
				# default instead, as Sink.openStream promises.
				from logHandler import log

				log.debug("ALSA has no PCM by the name configured; using the default")
		return self._openStream(DEFAULT_PCM, fmt, wake)

	def _openStream(self, name: str, fmt: StreamFormat, wake: Callable[[], None]) -> SinkStream:
		alsaFormat = _toAlsaFormat(fmt)
		lib = self.lib
		handle = ctypes.c_void_p()
		code = lib.snd_pcm_open(
			ctypes.byref(handle), name.encode(), SND_PCM_STREAM_PLAYBACK, SND_PCM_NONBLOCK
		)
		if code < 0:
			raise NoDevice(-code, f"ALSA could not open {name!r}: {_describe(lib, code)}")
		try:
			code = lib.snd_pcm_set_params(
				handle,
				alsaFormat,
				SND_PCM_ACCESS_RW_INTERLEAVED,
				fmt.channels,
				fmt.samplesPerSec,
				1,
				BUFFER_MS * 1000,
			)
			if code < 0:
				raise OSError(-code, f"ALSA could not set {name!r} to {fmt}: {_describe(lib, code)}")
			bufferSize = ctypes.c_ulong(0)
			periodSize = ctypes.c_ulong(0)
			target = fmt.samplesPerSec * BUFFER_MS // 1000
			if (
				lib.snd_pcm_get_params(handle, ctypes.byref(bufferSize), ctypes.byref(periodSize)) == 0
				and bufferSize.value
			):
				bufferFrames = min(target, bufferSize.value)
			else:
				bufferFrames = target
			self._neverStartByItself(handle)
		except BaseException:
			lib.snd_pcm_close(handle)
			raise
		return AlsaStream(self, handle, fmt, wake, bufferFrames)

	def _neverStartByItself(self, handle: ctypes.c_void_p) -> None:
		"""Set the PCM's start threshold beyond any count of frames, so that only start() starts it."""
		lib = self.lib
		params = ctypes.c_void_p()
		if lib.snd_pcm_sw_params_malloc(ctypes.byref(params)) < 0:
			raise OSError(errno.ENOMEM, "ALSA could not allocate software parameters")
		try:
			boundary = ctypes.c_ulong(0)
			for code in (
				lib.snd_pcm_sw_params_current(handle, params),
				lib.snd_pcm_sw_params_get_boundary(params, ctypes.byref(boundary)),
				lib.snd_pcm_sw_params_set_start_threshold(handle, params, boundary),
				lib.snd_pcm_sw_params(handle, params),
			):
				if code < 0:
					raise OSError(-code, f"ALSA could not set the start threshold: {_describe(lib, code)}")
		finally:
			lib.snd_pcm_sw_params_free(params)

	def devices(self) -> list[tuple[str, str]]:
		# The default PCM, which nvwave names itself; others are named in an asoundrc.
		return []

	def keepAwakeFor(self, deviceId: str, ms: int, noiseVolume: float) -> None:
		pass

	def stopKeepingAwake(self) -> None:
		pass

	def setGain(self, level: float) -> None:
		checkGain(level)
		self.gain = level

	def deliveredFrames(self) -> int:
		with self._lock:
			return self._deliveredFrames

	def _noteDelivered(self, frames: int) -> None:
		with self._lock:
			self._deliveredFrames += frames
