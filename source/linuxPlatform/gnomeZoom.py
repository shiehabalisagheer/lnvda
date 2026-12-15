"""NVDA's magnifier commands on GNOME, through GNOME Shell's own zoom.

NVDA's magnifier on Windows draws through the Windows magnification API, which Linux has not. GNOME Shell
has a full-screen magnifier of its own, which follows the focus, the caret and the pointer through
AT-SPI as NVDA's does, and which GNOME's Accessibility settings and Super+Alt+8 turn on. These commands
change its GSettings keys, so that what they set is what GNOME's own settings show, and it stays when
NVDA exits, as GNOME's setting:

	org.gnome.desktop.a11y.applications screen-magnifier-enabled
	org.gnome.desktop.a11y.magnifier    mag-factor, invert-lightness, color-saturation,
	                                    focus-tracking, caret-tracking, mouse-tracking

GNOME Shell's zoom works in GNOME's X11 session and in its Wayland session alike. Outside GNOME there is
nothing to drive, and the commands say so.
"""

from dataclasses import dataclass

from linuxPlatform import displayServer

APPLICATIONS_SCHEMA = "org.gnome.desktop.a11y.applications"
MAGNIFIER_SCHEMA = "org.gnome.desktop.a11y.magnifier"
ENABLED_KEY = "screen-magnifier-enabled"
FACTOR_KEY = "mag-factor"
#: GNOME's range for the zoom; NVDA's goes to 50.
MIN_FACTOR = 1.0
MAX_FACTOR = 32.0
#: The zoom's steps, as NVDA's magnifier takes them: up by one from 2, by a half below.
_STEPS = (1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 24.0, 32.0)
#: NVDA's colour filters, by the names its configuration keeps them under, and the invert-lightness and
#: color-saturation that GNOME gives each.
FILTERS = {
	"normal": (False, 1.0),
	"grayscale": (False, 0.0),
	"inverted": (True, 1.0),
}
#: NVDA's tracking modes, and GNOME's mode for the focus, caret and pointer with each.
TRACKING = {
	"center": "centered",
	"relative": "proportional",
}
TRACKING_KEYS = ("focus-tracking", "caret-tracking", "mouse-tracking")


class NotAvailable(Exception):
	"""There is no GNOME zoom to drive: this is not GNOME, or its settings' schemas are not installed.

	:ivar reason: NOT_GNOME or NO_SCHEMA, by which a command chooses what to say.
	"""

	def __init__(self, reason: str, detail: str):
		super().__init__(detail)
		self.reason = reason


NOT_GNOME = "notGnome"
NO_SCHEMA = "noSchema"


@dataclass
class _Settings:
	applications: object
	magnifier: object


def _settings() -> _Settings:
	if displayServer.compositor() != "gnome":
		raise NotAvailable(NOT_GNOME, "the magnifier needs GNOME, whose own zoom it drives")
	import gi

	gi.require_version("Gio", "2.0")
	from gi.repository import Gio

	source = Gio.SettingsSchemaSource.get_default()
	for schema in (APPLICATIONS_SCHEMA, MAGNIFIER_SCHEMA):
		if source is None or source.lookup(schema, True) is None:
			raise NotAvailable(
				NO_SCHEMA, f"GNOME's magnifier settings, the GSettings schema {schema}, are not installed"
			)
	return _Settings(Gio.Settings.new(APPLICATIONS_SCHEMA), Gio.Settings.new(MAGNIFIER_SCHEMA))


def _sync() -> None:
	from gi.repository import Gio

	Gio.Settings.sync()


def isAvailable() -> bool:
	try:
		_settings()
	except NotAvailable:
		return False
	return True


def isEnabled() -> bool:
	return _settings().applications.get_boolean(ENABLED_KEY)


def setEnabled(enabled: bool) -> None:
	_settings().applications.set_boolean(ENABLED_KEY, enabled)
	_sync()


def factor() -> float:
	return _settings().magnifier.get_double(FACTOR_KEY)


def setFactor(value: float) -> float:
	"""Set the zoom, held to GNOME's range; the zoom set."""
	value = min(max(value, MIN_FACTOR), MAX_FACTOR)
	_settings().magnifier.set_double(FACTOR_KEY, value)
	_sync()
	return value


def nextFactor(current: float, up: bool) -> float:
	"""The step after current, up or down: the nearest step past it."""
	if up:
		return next((step for step in _STEPS if step > current + 1e-6), MAX_FACTOR)
	return next((step for step in reversed(_STEPS) if step < current - 1e-6), MIN_FACTOR)


def zoom(up: bool) -> float:
	"""Zoom in or out by a step, turning the zoom on to zoom in; the zoom set."""
	settings = _settings()
	current = settings.magnifier.get_double(FACTOR_KEY)
	if not settings.applications.get_boolean(ENABLED_KEY):
		if not up:
			return current
		settings.applications.set_boolean(ENABLED_KEY, True)
		if current > MIN_FACTOR:
			# Turned on, the zoom is as it was last; that is the first step in.
			_sync()
			return current
	return setFactor(nextFactor(current, up))


def filter() -> str:
	magnifier = _settings().magnifier
	inverted = magnifier.get_boolean("invert-lightness")
	saturation = magnifier.get_double("color-saturation")
	if inverted:
		return "inverted"
	return "grayscale" if saturation < 0.5 else "normal"


def setFilter(name: str) -> None:
	inverted, saturation = FILTERS[name]
	magnifier = _settings().magnifier
	magnifier.set_boolean("invert-lightness", inverted)
	magnifier.set_double("color-saturation", saturation)
	_sync()


def cycleFilter() -> str:
	names = list(FILTERS)
	name = names[(names.index(filter()) + 1) % len(names)]
	setFilter(name)
	return name


def tracking() -> str:
	mode = _settings().magnifier.get_string("focus-tracking")
	return next((name for name, gnome in TRACKING.items() if gnome == mode), "center")


def setTracking(name: str) -> None:
	magnifier = _settings().magnifier
	for key in TRACKING_KEYS:
		magnifier.set_string(key, TRACKING[name])
	_sync()


def cycleTracking() -> str:
	names = list(TRACKING)
	name = names[(names.index(tracking()) + 1) % len(names)]
	setTracking(name)
	return name
