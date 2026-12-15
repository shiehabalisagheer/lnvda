"""The screen's pixels in a GNOME Wayland session, from the desktop's screenshot portal, for OCR.

In a Wayland session no program but the compositor may read the screen. Linda's GNOME Shell extension
gives the pixel under the pointer alone, on purpose, so that no program can read the screen through it.
OCR asks GNOME the way other programs do, through the screenshot portal:

	org.freedesktop.portal.Desktop /org/freedesktop/portal/desktop org.freedesktop.portal.Screenshot

Screenshot is called without asking the person (interactive false). The portal answers on a request
object with Response: 0 and the uri of a PNG of the whole desktop, or another number when it was refused
or failed. Linda reads the picture and removes the file, which is its own capture: the portal may keep
it among the person's pictures, and one is made for each recognition.

The picture is in the screen's own pixels, which with a scale of 200% are twice the desktop's logical
pixels that windows' places are measured in. The desktop's logical size is asked of Mutter's
DisplayConfig, so that an area in logical pixels can be found in the picture.
"""

import os
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

from logHandler import log

PORTAL_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENSHOT_INTERFACE = "org.freedesktop.portal.Screenshot"
REQUEST_INTERFACE = "org.freedesktop.portal.Request"
REQUEST_PATH_PREFIX = "/org/freedesktop/portal/desktop/request"
DISPLAY_CONFIG_NAME = "org.gnome.Mutter.DisplayConfig"
DISPLAY_CONFIG_PATH = "/org/gnome/Mutter/DisplayConfig"
DISPLAY_CONFIG_INTERFACE = "org.gnome.Mutter.DisplayConfig"
#: Seconds the portal is waited for: GNOME Shell takes the screenshot on its main loop, and the portal
#: may first be started.
TIMEOUT = 10.0
#: Milliseconds a D-Bus call that answers at once is waited for.
CALL_TIMEOUT_MS = 2000
#: Mutter's layout mode in which a monitor's place and size are logical pixels, its size being its
#: mode's divided by its scale. In the other, physical, they are the mode's own.
LOGICAL_LAYOUT = 1


class NotAvailable(Exception):
	"""The portal or GNOME refused the screenshot, gave none, or did not answer."""


@dataclass(frozen=True)
class Screenshot:
	#: The picture's size in its own pixels.
	width: int
	height: int
	#: Its pixels, blue, green, red and an unused byte each, the top row first.
	bgrx: bytes
	#: The picture's pixels in one of the desktop's logical pixels, across and down.
	scaleX: float
	scaleY: float

	def crop(self, x: int, y: int, w: int, h: int) -> tuple[bytearray, int, int]:
		"""The area from (x, y), w wide and h high in logical pixels, in the picture's own pixels: BGRX
		pixels and their width and height. What lies past the picture's edges is black."""
		left, top = round(x * self.scaleX), round(y * self.scaleY)
		width, height = max(1, round(w * self.scaleX)), max(1, round(h * self.scaleY))
		data = bytearray(width * height * 4)
		fromX, toX = max(left, 0), min(left + width, self.width)
		if fromX >= toX:
			return data, width, height
		for row in range(max(top, 0), min(top + height, self.height)):
			source = (row * self.width + fromX) * 4
			target = ((row - top) * width + fromX - left) * 4
			data[target : target + (toX - fromX) * 4] = self.bgrx[source : source + (toX - fromX) * 4]
		return data, width, height


_lock = threading.Lock()


def _bus():
	from gi.repository import Gio

	return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def _requestPath(connection, token: str) -> str:
	sender = connection.get_unique_name().lstrip(":").replace(".", "_")
	return f"{REQUEST_PATH_PREFIX}/{sender}/{token}"


def _askPortal() -> str:
	"""The path of the PNG the portal made of the whole desktop.

	The answer comes as a signal, heard on a main context of this thread's own, so that this may be
	called from any thread and the main loop is not needed.
	"""
	from gi.repository import Gio, GLib

	connection = _bus()
	token = f"lnvda_ocr_{secrets.token_hex(8)}"
	path = _requestPath(connection, token)
	answer: list[tuple[int, dict]] = []
	context = GLib.MainContext()
	context.push_thread_default()
	try:

		def responded(_connection, _sender, _path, _interface, _signal, parameters):
			answer.append(parameters.unpack())

		# The signal is listened for before the call, so that an answer as quick as the call is not lost.
		subscription = connection.signal_subscribe(
			None,
			REQUEST_INTERFACE,
			"Response",
			path,
			None,
			Gio.DBusSignalFlags.NONE,
			responded,
		)
		try:
			try:
				connection.call_sync(
					PORTAL_NAME,
					PORTAL_PATH,
					SCREENSHOT_INTERFACE,
					"Screenshot",
					GLib.Variant(
						"(sa{sv})",
						(
							"",
							{
								"handle_token": GLib.Variant("s", token),
								"interactive": GLib.Variant("b", False),
							},
						),
					),
					GLib.VariantType("(o)"),
					Gio.DBusCallFlags.NONE,
					CALL_TIMEOUT_MS,
					None,
				)
			except GLib.Error as e:
				raise NotAvailable(f"the screenshot portal does not answer: {e.message}") from None
			deadline = time.monotonic() + TIMEOUT
			while not answer and time.monotonic() < deadline:
				context.iteration(False) or time.sleep(0.01)
		finally:
			connection.signal_unsubscribe(subscription)
	finally:
		context.pop_thread_default()
	if not answer:
		raise NotAvailable("the screenshot portal gave no screenshot in time")
	response, results = answer[0]
	if response != 0:
		raise NotAvailable(f"the screenshot portal refused the screenshot ({response})")
	uri = results.get("uri", "")
	parsed = urlparse(uri)
	if parsed.scheme != "file" or not parsed.path:
		raise NotAvailable(f"the screenshot portal gave no file: {uri!r}")
	return unquote(parsed.path)


def _readPng(path: str) -> tuple[int, int, bytes]:
	"""The PNG's size and its pixels as BGRX."""
	import wx

	image = wx.Image()
	if not image.LoadFile(path, wx.BITMAP_TYPE_PNG) or not image.IsOk():
		raise NotAvailable("the screenshot portal's picture could not be read")
	width, height = image.GetWidth(), image.GetHeight()
	rgb = image.GetData()
	bgrx = bytearray(width * height * 4)
	for channel in range(3):
		bgrx[2 - channel :: 4] = rgb[channel::3]
	return width, height, bytes(bgrx)


def logicalDesktopSize() -> tuple[int, int] | None:
	"""The desktop's width and height in logical pixels, as Mutter lays its monitors out; None when
	Mutter does not say."""
	from gi.repository import Gio, GLib

	try:
		reply = _bus().call_sync(
			DISPLAY_CONFIG_NAME,
			DISPLAY_CONFIG_PATH,
			DISPLAY_CONFIG_INTERFACE,
			"GetCurrentState",
			None,
			None,
			Gio.DBusCallFlags.NO_AUTO_START,
			CALL_TIMEOUT_MS,
			None,
		)
	except GLib.Error as e:
		log.debug(f"Mutter's DisplayConfig does not answer: {e.message}")
		return None
	return _desktopSize(*reply.unpack())


def _desktopSize(_serial, monitors, logicalMonitors, properties) -> tuple[int, int] | None:
	"""The size GetCurrentState's answer gives the desktop, in logical pixels."""
	current: dict[tuple, tuple[int, int]] = {}
	for spec, modes, _props in monitors:
		for mode in modes:
			_id, width, height, _rate, _preferredScale, _scales, modeProps = mode
			if modeProps.get("is-current"):
				current[tuple(spec)] = (width, height)
	logical = int(properties.get("layout-mode", LOGICAL_LAYOUT)) == LOGICAL_LAYOUT
	right = bottom = 0
	for x, y, scale, transform, _primary, specs, _props in logicalMonitors:
		sizes = [current[tuple(spec)] for spec in specs if tuple(spec) in current]
		if not sizes:
			continue
		width, height = sizes[0]
		# Transforms 1, 3, 5 and 7 turn the monitor a quarter.
		if transform % 2:
			width, height = height, width
		if logical and scale > 0:
			width, height = round(width / scale), round(height / scale)
		right, bottom = max(right, x + width), max(bottom, y + height)
	if right <= 0 or bottom <= 0:
		return None
	return right, bottom


def take() -> Screenshot:
	"""The whole desktop, now.

	:raise NotAvailable: the portal or GNOME gave no screenshot.
	"""
	with _lock:
		path = _askPortal()
		try:
			width, height, bgrx = _readPng(path)
		finally:
			try:
				os.remove(path)
			except OSError as e:
				log.debugWarning(f"Could not remove the screenshot portal's picture: {e}")
	size = logicalDesktopSize()
	if size is None:
		scaleX = scaleY = 1.0
	else:
		scaleX, scaleY = width / size[0], height / size[1]
	return Screenshot(width, height, bgrx, scaleX, scaleY)
