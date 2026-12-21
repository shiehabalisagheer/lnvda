# A part of LNVDA
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Lowering the volume of other programs' sound, for audio ducking on Linux, and moving it to one
side, for sound split.

Windows lowers other programs itself when NVDA asks it to. On Linux the sound server does no such
thing, so this module does what Windows does: it lowers the volume of every playback stream that is
not LNVDA's own, and puts each one back when ducking ends. It talks to the sound server through
libpulse, which reaches PulseAudio and PipeWire's Pulse server (the sound server of Ubuntu and most
desktops) alike, whichever sink LNVDA itself plays through.

A stream counts as LNVDA's own when the process that plays it is LNVDA or one of its child
processes, so speech from a synthesizer that runs as a separate program is never lowered.

While ducking, streams that start are lowered as they appear. A stream whose volume someone changes
while it is lowered is left as they set it and not put back. The volumes to put back are also kept
in a file in the runtime directory, so that if LNVDA stops without putting them back, the next
start does.

For sound split, the same streams are given a volume for each channel: setChannelGains() keeps
other programs to the left or the right by silencing their channels on the other side. Ducking and
the split apply together, to the volume each stream had before either did.

All the work happens on a thread of its own, so setDucked() and setChannelGains() never wait on the
sound server.
"""

import ctypes
import json
import os
import threading
from pathlib import Path

from logHandler import log

from .audioOutput import pulseSink

#: How loud other programs are while ducked, as a fraction of their own volume.
#: Windows lowers other sounds by 80% when a screen reader asks it to.
DUCKED_LEVEL = 0.2

#: PulseAudio volumes are cubic: a volume of v plays at an amplitude of v**3.
_DUCKED_FACTOR = DUCKED_LEVEL ** (1 / 3)

#: The file that keeps the volumes to put back, in the runtime directory.
STATE_FILE = "lnvda-ducked-streams.json"

PA_CHANNELS_MAX = 32
#: The channel positions on the left and on the right; any other, such as mono or the centre, is
#: heard from both sides and keeps its volume in a split.
LEFT_POSITIONS = frozenset({1, 5, 8, 10, 45, 48})
RIGHT_POSITIONS = frozenset({2, 6, 9, 11, 46, 49})
PA_SUBSCRIPTION_MASK_SINK_INPUT = 0x0004
PA_SUBSCRIPTION_EVENT_FACILITY_MASK = 0x000F
PA_SUBSCRIPTION_EVENT_SINK_INPUT = 0x0002


class pa_channel_map(ctypes.Structure):
	_fields_ = [
		("channels", ctypes.c_uint8),
		("map", ctypes.c_int * PA_CHANNELS_MAX),
	]


class pa_cvolume(ctypes.Structure):
	_fields_ = [
		("channels", ctypes.c_uint8),
		("values", ctypes.c_uint32 * PA_CHANNELS_MAX),
	]


class pa_sink_input_info(ctypes.Structure):
	_fields_ = [
		("index", ctypes.c_uint32),
		("name", ctypes.c_char_p),
		("owner_module", ctypes.c_uint32),
		("client", ctypes.c_uint32),
		("sink", ctypes.c_uint32),
		("sample_spec", pulseSink.pa_sample_spec),
		("channel_map", pa_channel_map),
		("volume", pa_cvolume),
		("buffer_usec", ctypes.c_uint64),
		("sink_usec", ctypes.c_uint64),
		("resample_method", ctypes.c_char_p),
		("driver", ctypes.c_char_p),
		("mute", ctypes.c_int),
		("proplist", ctypes.c_void_p),
		("corked", ctypes.c_int),
		("has_volume", ctypes.c_int),
		("volume_writable", ctypes.c_int),
		("format", ctypes.c_void_p),
	]


_InfoCallback = ctypes.CFUNCTYPE(
	None,
	ctypes.c_void_p,
	ctypes.POINTER(pa_sink_input_info),
	ctypes.c_int,
	ctypes.c_void_p,
)
_SuccessCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
_SubscribeCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_void_p)
_StateCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)


def _addPrototypes(lib: ctypes.CDLL) -> None:
	handle = ctypes.c_void_p
	lib.pa_context_get_sink_input_info_list.restype = handle
	lib.pa_context_get_sink_input_info_list.argtypes = [handle, _InfoCallback, ctypes.c_void_p]
	lib.pa_context_set_sink_input_volume.restype = handle
	lib.pa_context_set_sink_input_volume.argtypes = [
		handle,
		ctypes.c_uint32,
		ctypes.POINTER(pa_cvolume),
		_SuccessCallback,
		ctypes.c_void_p,
	]
	lib.pa_context_set_subscribe_callback.restype = None
	lib.pa_context_set_subscribe_callback.argtypes = [handle, _SubscribeCallback, ctypes.c_void_p]
	lib.pa_context_subscribe.restype = handle
	lib.pa_context_subscribe.argtypes = [handle, ctypes.c_int, _SuccessCallback, ctypes.c_void_p]
	lib.pa_proplist_gets.restype = ctypes.c_char_p
	lib.pa_proplist_gets.argtypes = [handle, ctypes.c_char_p]


def _parentOf(pid: int) -> int | None:
	try:
		stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
	except OSError:
		return None
	# The command name may hold spaces and brackets, so the fields start after its last bracket.
	fields = stat[stat.rfind(")") + 2 :].split()
	try:
		return int(fields[1])
	except (IndexError, ValueError):
		return None


def isOwnProcess(pid: int | None, ownPid: int | None = None) -> bool:
	"""Whether pid is this process or one of its descendants."""
	if pid is None:
		return False
	ownPid = os.getpid() if ownPid is None else ownPid
	seen = set()
	while pid and pid > 1 and pid not in seen:
		if pid == ownPid:
			return True
		seen.add(pid)
		pid = _parentOf(pid)
	return False


def duckedVolume(volume: tuple[int, ...]) -> tuple[int, ...]:
	return tuple(round(v * _DUCKED_FACTOR) for v in volume)


def splitVolume(
	volume: tuple[int, ...],
	positions: tuple[int, ...],
	gains: tuple[float, float],
) -> tuple[int, ...]:
	"""The volume with each left channel scaled by gains[0] and each right channel by gains[1], as
	amplitudes."""
	left, right = (g ** (1 / 3) for g in gains)
	return tuple(
		round(v * left) if p in LEFT_POSITIONS else round(v * right) if p in RIGHT_POSITIONS else v
		for v, p in zip(volume, positions)
	)


#: How far apart two volumes may be and still count as the same: PipeWire stores volumes as floating
#: point numbers, so a volume set may read back a step or two off.
_SAME_VOLUME = 0x10000 // 100


def sameVolume(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
	return len(a) == len(b) and all(abs(x - y) <= _SAME_VOLUME for x, y in zip(a, b))


def _stateFile() -> Path | None:
	runtime = os.environ.get("XDG_RUNTIME_DIR")
	if not runtime or not os.path.isdir(runtime):
		return None
	return Path(runtime) / STATE_FILE


class _Stream:
	__slots__ = ("index", "pid", "positions", "volume", "writable")

	def __init__(
		self,
		index: int,
		pid: int | None,
		volume: tuple[int, ...],
		writable: bool,
		positions: tuple[int, ...] = (),
	) -> None:
		self.index = index
		self.pid = pid
		self.volume = volume
		self.positions = positions
		self.writable = writable


class StreamDucker:
	"""Lowers other programs' playback streams on the sound server while ducked, and keeps them to
	one side while split.

	@raise OSError: if libpulse cannot be loaded or no sound server answers.
	"""

	def __init__(self) -> None:
		self._lib = pulseSink._loadLibrary()
		_addPrototypes(self._lib)
		self._mainloop = None
		self._context = None
		#: Streams lowered by us: index -> (pid, volume to put back, volume we set).
		self._lowered: dict[int, tuple[int | None, tuple[int, ...], tuple[int, ...]]] = {}
		self._wanted = False
		self._ducked = False
		#: The gains of other programs' left and right channels, or None for no split.
		self._wantedGains: tuple[float, float] | None = None
		self._gains: tuple[float, float] | None = None
		self._changed = False
		self._closing = False
		self._condition = threading.Condition()
		self._applied = threading.Event()
		self._applied.set()
		self._found: list[_Stream] = []
		self._stateCb = _StateCallback(self._onState)
		self._infoCb = _InfoCallback(self._onInfo)
		self._successCb = _SuccessCallback(self._onSuccess)
		self._subscribeCb = _SubscribeCallback(self._onEvent)
		self._connect()
		self._putBackLeftOver()
		self._thread = threading.Thread(target=self._run, name="LNVDA audio ducking", daemon=True)
		self._thread.start()

	# The sound server connection.

	def _connect(self) -> None:
		lib = self._lib
		self._mainloop = lib.pa_threaded_mainloop_new()
		if not self._mainloop:
			raise OSError("could not create a PulseAudio mainloop")
		if lib.pa_threaded_mainloop_start(self._mainloop) < 0:
			lib.pa_threaded_mainloop_free(self._mainloop)
			self._mainloop = None
			raise OSError("could not start a PulseAudio mainloop")
		lib.pa_threaded_mainloop_lock(self._mainloop)
		try:
			api = lib.pa_threaded_mainloop_get_api(self._mainloop)
			self._context = lib.pa_context_new(api, b"LNVDA audio ducking")
			if not self._context:
				raise OSError("could not create a PulseAudio context")
			lib.pa_context_set_state_callback(self._context, self._stateCb, None)
			if lib.pa_context_connect(self._context, None, pulseSink.PA_CONTEXT_NOAUTOSPAWN, None) < 0:
				raise OSError("no PulseAudio or PipeWire sound server answered")
			while True:
				state = lib.pa_context_get_state(self._context)
				if state == pulseSink.PA_CONTEXT_READY:
					break
				if state in (pulseSink.PA_CONTEXT_FAILED, pulseSink.PA_CONTEXT_TERMINATED):
					raise OSError("the connection to the sound server failed")
				lib.pa_threaded_mainloop_wait(self._mainloop)
			lib.pa_context_set_subscribe_callback(self._context, self._subscribeCb, None)
			self._finish(
				lib.pa_context_subscribe(
					self._context, PA_SUBSCRIPTION_MASK_SINK_INPUT, self._successCb, None
				),
			)
		except BaseException:
			lib.pa_threaded_mainloop_unlock(self._mainloop)
			self._disconnect()
			raise
		lib.pa_threaded_mainloop_unlock(self._mainloop)

	def _disconnect(self) -> None:
		lib = self._lib
		if not self._mainloop:
			return
		lib.pa_threaded_mainloop_lock(self._mainloop)
		try:
			if self._context:
				lib.pa_context_set_state_callback(self._context, None, None)
				lib.pa_context_set_subscribe_callback(self._context, _SubscribeCallback(), None)
				lib.pa_context_disconnect(self._context)
				lib.pa_context_unref(self._context)
				self._context = None
		finally:
			lib.pa_threaded_mainloop_unlock(self._mainloop)
		lib.pa_threaded_mainloop_stop(self._mainloop)
		lib.pa_threaded_mainloop_free(self._mainloop)
		self._mainloop = None

	def _live(self) -> bool:
		return bool(self._context) and (
			self._lib.pa_context_get_state(self._context) == pulseSink.PA_CONTEXT_READY
		)

	def _finish(self, op: ctypes.c_void_p) -> None:
		"""Waits, with the mainloop locked, for an operation to end."""
		if not op:
			return
		lib = self._lib
		try:
			while lib.pa_operation_get_state(op) == pulseSink.PA_OPERATION_RUNNING:
				if not self._live():
					lib.pa_operation_cancel(op)
					break
				lib.pa_threaded_mainloop_wait(self._mainloop)
		finally:
			lib.pa_operation_unref(op)

	def _onState(self, context, userdata) -> None:
		self._lib.pa_threaded_mainloop_signal(self._mainloop, 0)
		with self._condition:
			self._changed = True
			self._condition.notify()

	def _onSuccess(self, context, success, userdata) -> None:
		self._lib.pa_threaded_mainloop_signal(self._mainloop, 0)

	def _onEvent(self, context, event, index, userdata) -> None:
		if event & PA_SUBSCRIPTION_EVENT_FACILITY_MASK != PA_SUBSCRIPTION_EVENT_SINK_INPUT:
			return
		with self._condition:
			if self._ducked or self._gains is not None or self._lowered:
				self._changed = True
				self._condition.notify()

	def _onInfo(self, context, info, eol, userdata) -> None:
		if eol or not info:
			self._lib.pa_threaded_mainloop_signal(self._mainloop, 0)
			return
		i = info.contents
		pidText = self._lib.pa_proplist_gets(i.proplist, b"application.process.id") if i.proplist else None
		try:
			pid = int(pidText) if pidText else None
		except ValueError:
			pid = None
		channels = min(i.volume.channels, PA_CHANNELS_MAX)
		self._found.append(
			_Stream(
				i.index,
				pid,
				tuple(i.volume.values[:channels]),
				bool(i.has_volume and i.volume_writable and channels),
				tuple(i.channel_map.map[: min(i.channel_map.channels, channels)]),
			),
		)

	def _streams(self) -> dict[int, _Stream]:
		lib = self._lib
		lib.pa_threaded_mainloop_lock(self._mainloop)
		try:
			if not self._live():
				raise OSError("the sound server went away")
			self._found = []
			self._finish(lib.pa_context_get_sink_input_info_list(self._context, self._infoCb, None))
			found, self._found = self._found, []
		finally:
			lib.pa_threaded_mainloop_unlock(self._mainloop)
		return {s.index: s for s in found}

	def _setVolume(self, index: int, volume: tuple[int, ...]) -> None:
		cvolume = pa_cvolume()
		cvolume.channels = len(volume)
		for n, v in enumerate(volume):
			cvolume.values[n] = v
		lib = self._lib
		lib.pa_threaded_mainloop_lock(self._mainloop)
		try:
			if self._live():
				self._finish(
					lib.pa_context_set_sink_input_volume(
						self._context,
						index,
						ctypes.byref(cvolume),
						self._successCb,
						None,
					),
				)
		finally:
			lib.pa_threaded_mainloop_unlock(self._mainloop)

	# Lowering and putting back.

	@staticmethod
	def _target(
		volume: tuple[int, ...],
		positions: tuple[int, ...],
		ducked: bool,
		gains: tuple[float, float] | None,
	) -> tuple[int, ...]:
		"""The volume to give a stream whose own volume is volume."""
		if ducked:
			volume = duckedVolume(volume)
		if gains is not None and len(positions) == len(volume):
			volume = splitVolume(volume, positions, gains)
		return volume

	def _lower(
		self,
		streams: dict[int, _Stream],
		ducked: bool = True,
		gains: tuple[float, float] | None = None,
	) -> None:
		# Forget streams that ended, and those whose volume someone else changed while lowered.
		for index, (pid, original, lowered) in list(self._lowered.items()):
			stream = streams.get(index)
			if stream is None or stream.pid != pid or not sameVolume(stream.volume, lowered):
				del self._lowered[index]
				continue
			# Ducking or the split changed since this stream was lowered.
			target = self._target(original, stream.positions, ducked, gains)
			if not sameVolume(target, lowered):
				self._lowered[index] = (pid, original, target)
				self._setVolume(index, target)
		ownPid = os.getpid()
		for index, stream in streams.items():
			if index in self._lowered or not stream.writable or isOwnProcess(stream.pid, ownPid):
				continue
			lowered = self._target(stream.volume, stream.positions, ducked, gains)
			if sameVolume(lowered, stream.volume):
				continue
			self._lowered[index] = (stream.pid, stream.volume, lowered)
			self._setVolume(index, lowered)

	def _putBack(self, streams: dict[int, _Stream]) -> None:
		for index, (pid, original, lowered) in list(self._lowered.items()):
			stream = streams.get(index)
			if stream is not None and stream.pid == pid and sameVolume(stream.volume, lowered):
				self._setVolume(index, original)
		self._lowered.clear()

	def _saveState(self) -> None:
		path = _stateFile()
		if path is None:
			return
		try:
			if not self._lowered:
				path.unlink(missing_ok=True)
				return
			state = {
				str(index): {"pid": pid, "volume": list(original), "lowered": list(lowered)}
				for index, (pid, original, lowered) in self._lowered.items()
			}
			temporary = path.with_name(f".{path.name}.{os.getpid()}")
			temporary.write_text(json.dumps(state), encoding="utf-8")
			os.replace(temporary, path)
		except OSError:
			log.debugWarning("Could not keep the volumes of lowered streams", exc_info=True)

	def _putBackLeftOver(self) -> None:
		"""Puts back streams that a previous LNVDA lowered and did not put back."""
		path = _stateFile()
		if path is None or not path.exists():
			return
		try:
			state = json.loads(path.read_text(encoding="utf-8"))
			self._lowered = {
				int(index): (entry["pid"], tuple(entry["volume"]), tuple(entry["lowered"]))
				for index, entry in state.items()
			}
		except (OSError, ValueError, KeyError, TypeError, AttributeError):
			log.debugWarning("Ignoring an unreadable list of lowered streams", exc_info=True)
			self._lowered = {}
		try:
			self._putBack(self._streams())
		except OSError:
			log.debugWarning("Could not put back streams left lowered", exc_info=True)
		self._lowered.clear()
		self._saveState()

	def _run(self) -> None:
		while True:
			with self._condition:
				while not self._changed and not self._closing:
					self._condition.wait()
				closing = self._closing
				self._changed = False
				ducked = self._wanted and not closing
				gains = None if closing else self._wantedGains
			wanted = ducked or gains is not None
			try:
				if (wanted or self._lowered) and not self._live():
					# The sound server restarted: its streams, and their numbers, are new.
					self._lowered.clear()
					self._disconnect()
					self._connect()
				if wanted or self._lowered:
					streams = self._streams()
					if wanted:
						self._lower(streams, ducked, gains)
					else:
						self._putBack(streams)
					self._saveState()
			except OSError:
				log.debugWarning("Audio ducking could not reach the sound server", exc_info=True)
			with self._condition:
				self._ducked = ducked
				self._gains = gains
				if (self._wanted == ducked and self._wantedGains == gains) or closing:
					self._applied.set()
			if closing:
				return

	# The interface.

	def setDucked(self, ducked: bool) -> None:
		"""Asks for other programs to be lowered, or put back, without waiting for it."""
		with self._condition:
			if self._closing:
				return
			self._wanted = ducked
			self._changed = True
			self._applied.clear()
			self._condition.notify()

	def setChannelGains(self, gains: tuple[float, float] | None) -> None:
		"""Asks for other programs' left and right channels to be given these gains, as amplitudes from
		0 to 1, or for no split with None, without waiting for it."""
		with self._condition:
			if self._closing:
				return
			self._wantedGains = None if gains is None else (float(gains[0]), float(gains[1]))
			self._changed = True
			self._applied.clear()
			self._condition.notify()

	def waitApplied(self, timeout: float) -> bool:
		"""Waits until the sound server has what setDucked and setChannelGains last asked for."""
		return self._applied.wait(timeout)

	def close(self) -> None:
		"""Puts every lowered stream back and disconnects."""
		with self._condition:
			if self._closing:
				return
			self._closing = True
			self._changed = True
			self._condition.notify()
		self._thread.join(5)
		self._disconnect()
