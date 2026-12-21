# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2015-2025 NV Access Limited
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Audio ducking: lowering the volume of other programs while NVDA speaks, or all the time.

The modes, the reference counting, the delay before unducking and the AudioDucker interface are
NVDA's. On Linux there is no system service that ducks for a screen reader, so the lowering itself is
done by linuxPlatform.streamDucking, through the PulseAudio or PipeWire sound server.
"""

import threading
import time
from enum import IntEnum

import config
from logHandler import log
from utils.displayString import DisplayStringIntEnum


def _isDebug():
	return config.conf["debugLog"]["audioDucking"]


class AudioDuckingMode(DisplayStringIntEnum):
	NONE = 0
	OUTPUTTING = 1
	ALWAYS = 2

	@property
	def _displayStringLabels(self) -> dict[IntEnum, str]:
		return {
			# Translators: An audio ducking mode which specifies how NVDA affects the volume of other applications.
			# See the Audio Ducking Mode section of the User Guide for details.
			AudioDuckingMode.NONE: _("No ducking"),
			# Translators: An audio ducking mode which specifies how NVDA affects the volume of other applications.
			# See the Audio Ducking Mode section of the User Guide for details.
			AudioDuckingMode.OUTPUTTING: _("Duck when outputting speech and sounds"),
			# Translators: An audio ducking mode which specifies how NVDA affects the volume of other applications.
			# See the Audio Ducking Mode section of the User Guide for details.
			AudioDuckingMode.ALWAYS: _("Always duck"),
		}


#: The longest that speech waits for other programs to be lowered when ducking starts.
INITIAL_DUCKING_DELAY = 0.15

_audioDuckingMode = 0
_duckingRefCount = 0
_duckingRefCountLock = threading.RLock()
_lastDuckedTime = 0
#: The connection to the sound server, made the first time a mode that ducks is chosen.
_ducker = None
#: Whether initialize() ran, and no sound server has failed to answer since.
_isAudioDuckingSupported = False


def _setDuckingState(switch):
	global _lastDuckedTime
	with _duckingRefCountLock:
		if _ducker is None:
			return
		if _isDebug():
			log.debug(f"Ducking {'on' if switch else 'off'}")
		_ducker.setDucked(switch)
		if switch:
			_lastDuckedTime = time.time()


def _ensureDucked():
	global _duckingRefCount
	with _duckingRefCountLock:
		_duckingRefCount += 1
		if _isDebug():
			log.debug("Increased ref count, _duckingRefCount=%d" % _duckingRefCount)  # noqa: UP031
		if _duckingRefCount == 1 and _audioDuckingMode != AudioDuckingMode.NONE:
			_setDuckingState(True)
			delta = 0
		else:
			delta = time.time() - _lastDuckedTime
		return delta


def _unensureDucked(delay=True):
	global _duckingRefCount
	if delay:
		import core

		if _isDebug():
			log.debug("Queuing _unensureDucked")
		try:
			core.callLater(1000, _unensureDucked, False)
			return
		except core.NVDANotInitializedError:
			# If the wx.App has not been initialized, audio ducking callbacks
			# will fail as they rely on wx.CallLater/wx.CallAfter
			log.debugWarning("wx App not initialized, unducking immediately")
	with _duckingRefCountLock:
		if not _isAudioDuckingSupported or _duckingRefCount <= 0:
			# Ducking ended with NVDA while this was queued.
			return
		_duckingRefCount -= 1
		if _isDebug():
			log.debug("Decreased  ref count, _duckingRefCount=%d" % _duckingRefCount)  # noqa: UP031
		if _duckingRefCount == 0 and _audioDuckingMode != AudioDuckingMode.NONE:
			_setDuckingState(False)


def setAudioDuckingMode(mode):
	global _audioDuckingMode
	if not isAudioDuckingSupported():
		raise RuntimeError("audio ducking not supported")
	if mode < 0 or mode >= len(AudioDuckingMode):
		raise ValueError("%s is not an audio ducking mode")
	with _duckingRefCountLock:
		if mode != AudioDuckingMode.NONE and not _connect():
			return
		oldMode = _audioDuckingMode
		_audioDuckingMode = mode
		if _isDebug():
			log.debug("Switched modes from %s, to %s" % (oldMode, mode))  # noqa: UP031
		if oldMode == AudioDuckingMode.NONE and mode != AudioDuckingMode.NONE and _duckingRefCount > 0:
			_setDuckingState(True)
		elif oldMode != AudioDuckingMode.NONE and mode == AudioDuckingMode.NONE and _duckingRefCount > 0:
			_setDuckingState(False)
		if oldMode != AudioDuckingMode.ALWAYS and mode == AudioDuckingMode.ALWAYS:
			_ensureDucked()
		elif oldMode == AudioDuckingMode.ALWAYS and mode != AudioDuckingMode.ALWAYS:
			_unensureDucked(delay=False)


def _connect() -> bool:
	"""Connects to the sound server if not yet connected, and says whether ducking can be done."""
	global _ducker, _isAudioDuckingSupported
	if _ducker is not None:
		return True
	from linuxPlatform import streamDucking

	try:
		_ducker = streamDucking.StreamDucker()
	except OSError:
		log.info("Audio ducking is not available: no PulseAudio or PipeWire sound server", exc_info=True)
		_isAudioDuckingSupported = False
		return False
	return True


def _setOtherChannelGains(gains: tuple[float, float] | None) -> bool:
	"""Gives other programs' left and right channels these gains, for sound split, through the same
	connection to the sound server as ducking, so that the two apply together; None ends the split.

	:return: Whether the sound server could be reached.
	"""
	with _duckingRefCountLock:
		if gains is None and _ducker is None:
			return True
		if not _connect():
			return False
		_ducker.setChannelGains(gains)
	return True


def initialize():
	"""Takes up the configured mode.
	Nothing connects to the sound server until a mode that ducks is chosen, and ducking is not
	supported where no PulseAudio or PipeWire sound server then answers.
	"""
	global _isAudioDuckingSupported
	_isAudioDuckingSupported = True
	setAudioDuckingMode(config.conf["audio"]["audioDuckingMode"])
	config.post_configProfileSwitch.register(handlePostConfigProfileSwitch)


def terminate():
	"""Puts other programs' volume back and disconnects from the sound server."""
	global _ducker, _audioDuckingMode, _duckingRefCount, _isAudioDuckingSupported
	with _duckingRefCountLock:
		ducker, _ducker = _ducker, None
		_audioDuckingMode = AudioDuckingMode.NONE
		_duckingRefCount = 0
		wasInitialized, _isAudioDuckingSupported = _isAudioDuckingSupported, False
	if wasInitialized:
		config.post_configProfileSwitch.unregister(handlePostConfigProfileSwitch)
	if ducker is not None:
		ducker.close()


def isAudioDuckingSupported():
	return _isAudioDuckingSupported


def handlePostConfigProfileSwitch():
	if isAudioDuckingSupported():
		setAudioDuckingMode(config.conf["audio"]["audioDuckingMode"])


class AudioDucker:
	"""Create one of these objects to manage ducking of background audio.
	Use the enable and disable methods on this object to denote when you require audio to be ducked.
	If this object is deleted while ducking is still enabled, the object will automatically disable ducking first.
	"""

	def __init__(self):
		if not isAudioDuckingSupported():
			raise RuntimeError("audio ducking not supported")
		self._enabled = False
		self._lock = threading.Lock()

	def __del__(self):
		if self._enabled:
			self.disable()

	def enable(self):
		"""Tells NVDA that you require that background audio be ducked from now until you call disable.
		This method may block for a short time while background audio ducks to a suitable level.
		It is safe to call this method more than once.
		@returns: True if ducking was enabled,
			false if ducking was subsiquently disabled while waiting for the background audio to drop.
		"""
		debug = _isDebug()
		with self._lock:
			if self._enabled:
				if debug:
					log.debug("ignoring duplicate enable")
				return True
			self._enabled = True
			if debug:
				log.debug("enabling")
			whenWasDucked = _ensureDucked()
			deltaMS = int((INITIAL_DUCKING_DELAY - whenWasDucked) * 1000)
			ducker = _ducker
			if deltaMS <= 0 or _audioDuckingMode == AudioDuckingMode.NONE or ducker is None:
				return True
		# Speech starts once other programs are lowered, or after the delay at most.
		lowered = ducker.waitApplied(deltaMS / 1000)
		if debug:
			log.debug("background audio lowered" if lowered else "timeout exceeded")
		return self._enabled

	def disable(self):
		"""Tells NVDA that you no longer require audio to be ducked.
		while other AudioDucker objects are still enabled, audio will remain ducked.
		It is safe to call this method more than once.
		"""
		with self._lock:
			if not self._enabled:
				if _isDebug():
					log.debug("Ignoring duplicate disable")
				return True
			self._enabled = False
			if _isDebug():
				log.debug("disabling")
			_unensureDucked()
			return True
