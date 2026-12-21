# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2024 NV Access Limited
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Sound split: NVDA's speech and sounds on one side, other programs' audio on the other.

The states, the command that cycles through them and the settings are NVDA's. On Windows NVDA sets
the channel volumes of every audio session. On Linux its own audio gets the gains in wasapi, which
plays mono as stereo for this, and other programs' streams get them on the sound server, through
the connection audio ducking uses (linuxPlatform.streamDucking). A stream with no left or right
channel, such as a mono one, is heard from both sides whatever the state.
"""

from enum import IntEnum, unique

import audioDucking
import config
import ui
import wasapi
from logHandler import log
from utils.displayString import DisplayStringIntEnum

VolumeTupleT = tuple[float, float]


@unique
class SoundSplitState(DisplayStringIntEnum):
	OFF = 0
	NVDA_BOTH_APPS_BOTH = 1
	NVDA_LEFT_APPS_RIGHT = 2
	NVDA_LEFT_APPS_BOTH = 3
	NVDA_RIGHT_APPS_LEFT = 4
	NVDA_RIGHT_APPS_BOTH = 5
	NVDA_BOTH_APPS_LEFT = 6
	NVDA_BOTH_APPS_RIGHT = 7

	@property
	def _displayStringLabels(self) -> dict[IntEnum, str]:
		return {
			# Translators: Sound split state
			SoundSplitState.OFF: pgettext("SoundSplit", "Sound split disabled"),
			SoundSplitState.NVDA_BOTH_APPS_BOTH: pgettext(
				"SoundSplit",
				# Translators: Sound split state
				"NVDA in both channels and applications in both channels",
			),
			# Translators: Sound split state
			SoundSplitState.NVDA_LEFT_APPS_RIGHT: _("NVDA on the left and applications on the right"),
			# Translators: Sound split state
			SoundSplitState.NVDA_LEFT_APPS_BOTH: _("NVDA on the left and applications in both channels"),
			# Translators: Sound split state
			SoundSplitState.NVDA_RIGHT_APPS_LEFT: _("NVDA on the right and applications on the left"),
			# Translators: Sound split state
			SoundSplitState.NVDA_RIGHT_APPS_BOTH: _("NVDA on the right and applications in both channels"),
			# Translators: Sound split state
			SoundSplitState.NVDA_BOTH_APPS_LEFT: _("NVDA in both channels and applications on the left"),
			# Translators: Sound split state
			SoundSplitState.NVDA_BOTH_APPS_RIGHT: _("NVDA in both channels and applications on the right"),
		}

	def getAppVolume(self) -> VolumeTupleT:
		match self:
			case (
				SoundSplitState.NVDA_BOTH_APPS_BOTH
				| SoundSplitState.NVDA_LEFT_APPS_BOTH
				| SoundSplitState.NVDA_RIGHT_APPS_BOTH
			):
				return (1.0, 1.0)
			case SoundSplitState.NVDA_RIGHT_APPS_LEFT | SoundSplitState.NVDA_BOTH_APPS_LEFT:
				return (1.0, 0.0)
			case SoundSplitState.NVDA_LEFT_APPS_RIGHT | SoundSplitState.NVDA_BOTH_APPS_RIGHT:
				return (0.0, 1.0)
			case _:
				raise RuntimeError(f"Unexpected or unknown state {self=}")

	def getNVDAVolume(self) -> VolumeTupleT:
		match self:
			case (
				SoundSplitState.NVDA_BOTH_APPS_BOTH
				| SoundSplitState.NVDA_BOTH_APPS_LEFT
				| SoundSplitState.NVDA_BOTH_APPS_RIGHT
			):
				return (1.0, 1.0)
			case SoundSplitState.NVDA_LEFT_APPS_RIGHT | SoundSplitState.NVDA_LEFT_APPS_BOTH:
				return (1.0, 0.0)
			case SoundSplitState.NVDA_RIGHT_APPS_LEFT | SoundSplitState.NVDA_RIGHT_APPS_BOTH:
				return (0.0, 1.0)
			case _:
				raise RuntimeError(f"Unexpected or unknown state {self=}")


def initialize() -> None:
	state = SoundSplitState(config.conf["audio"]["soundSplitState"])
	_setSoundSplitState(state, initial=True)


def terminate() -> None:
	"""Gives every program both channels again."""
	_setSoundSplitState(SoundSplitState.OFF)


def _setSoundSplitState(state: SoundSplitState, initial: bool = False) -> dict:
	"""Apply state to NVDA's own audio and to other programs'.

	:return: As upstream's, whether a stream could not be split; on Linux the sound server not
		answering counts as such.
	"""
	if state == SoundSplitState.OFF:
		if initial:
			return {"foundSessionWithNot2Channels": False}
		wasapi.setChannelGains(1.0, 1.0)
		audioDucking._setOtherChannelGains(None)
		return {"foundSessionWithNot2Channels": False}
	wasapi.setChannelGains(*state.getNVDAVolume())
	reached = audioDucking._setOtherChannelGains(state.getAppVolume())
	if not reached:
		log.warning("Sound split could not reach the sound server for other programs' audio")
	return {"foundSessionWithNot2Channels": not reached}


def _toggleSoundSplitState() -> None:
	state = SoundSplitState(config.conf["audio"]["soundSplitState"])
	allowedStates: list[int] = config.conf["audio"]["includedSoundSplitModes"]
	try:
		i = allowedStates.index(state)
	except ValueError:
		# State not found, resetting to default (OFF)
		i = -1
	i = (i + 1) % len(allowedStates)
	newState = SoundSplitState(allowedStates[i])
	result = _setSoundSplitState(newState)
	config.conf["audio"]["soundSplitState"] = newState.value
	ui.message(newState.displayString)
	if result["foundSessionWithNot2Channels"]:
		msg = _(
			# Translators: warning message when sound split cannot move other programs' audio, on Linux
			# because no PulseAudio or PipeWire sound server answers.
			"Warning: couldn't set volumes for other applications: the sound server does not answer.",
		)
		ui.message(msg)
