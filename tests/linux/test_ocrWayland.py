"""OCR in a GNOME Wayland session: the screen from the desktop's screenshot portal, an area of it found in
the desktop's logical pixels as Mutter lays the monitors out, and the navigator object placed on the
screen through Linda's GNOME Shell extension.

Neither the portal nor GNOME Shell is in the rig: the portal and Mutter's DisplayConfig are played on the
rig's own session bus by a connection of the child's. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_ocrWayland.py'
"""

import textwrap
from pathlib import Path

import harness

UNSET = dict.fromkeys(
	[
		"XDG_SESSION_TYPE",
		"WAYLAND_DISPLAY",
		"GAMESCOPE_WAYLAND_DISPLAY",
		"SWAYSOCK",
		"NIRI_SOCKET",
		"HYPRLAND_INSTANCE_SIGNATURE",
	]
)
GNOME_WAYLAND = {**UNSET, "LINDA_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}
KDE_WAYLAND = {**UNSET, "LINDA_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE"}

PRELUDE = '''
import os
import struct
import threading
import zlib

from gi.repository import Gio, GLib

from linuxPlatform import screenshotPortal

PORTAL_XML = """
<node>
  <interface name="org.freedesktop.portal.Screenshot">
    <method name="Screenshot">
      <arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/>
    </method>
  </interface>
</node>"""
DISPLAY_CONFIG_XML = """
<node>
  <interface name="org.gnome.Mutter.DisplayConfig">
    <method name="GetCurrentState">
      <arg type="u" direction="out"/>
      <arg type="a((ssss)a(siiddada{sv})a{sv})" direction="out"/>
      <arg type="a(iiduba(ssss)a{sv})" direction="out"/>
      <arg type="a{sv}" direction="out"/>
    </method>
  </interface>
</node>"""
#: The picture the portal gives: 8 by 4 pixels, each red 30 times its column, green 60 times its row.
WIDTH, HEIGHT = 8, 4


def pixel(x, y):
	return (30 * x, 60 * y, 7)


def png(path):
	rows = b"".join(b"\\0" + bytes(c for x in range(WIDTH) for c in pixel(x, y)) for y in range(HEIGHT))

	def chunk(kind, data):
		return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

	with open(path, "wb") as f:
		f.write(b"\\x89PNG\\r\\n\\x1a\\n")
		f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)))
		f.write(chunk(b"IDAT", zlib.compress(rows)))
		f.write(chunk(b"IEND", b""))


class Desktop:
	"""The portal and Mutter, on their names, on a connection and a thread of their own."""

	def __init__(self, directory, response=0, scale=2.0):
		self.directory = directory
		self.response = response
		self.scale = scale
		self.requests = []
		self.files = []
		self._context = GLib.MainContext.new()
		self._loop = GLib.MainLoop.new(self._context, False)
		ready = threading.Event()
		threading.Thread(target=self._run, args=(ready,), daemon=True).start()
		assert ready.wait(10)

	def _own(self, name):
		self.connection.call_sync(
			"org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
			GLib.Variant("(su)", (name, 4)), GLib.VariantType("(u)"), 0, 2000, None,
		)

	def _run(self, ready):
		self._context.push_thread_default()
		address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
		self.connection = Gio.DBusConnection.new_for_address_sync(
			address,
			Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
			None,
			None,
		)
		portal = Gio.DBusNodeInfo.new_for_xml(PORTAL_XML).interfaces[0]
		self.connection.register_object(screenshotPortal.PORTAL_PATH, portal, self._screenshot, None, None)
		mutter = Gio.DBusNodeInfo.new_for_xml(DISPLAY_CONFIG_XML).interfaces[0]
		self.connection.register_object(screenshotPortal.DISPLAY_CONFIG_PATH, mutter, self._state, None, None)
		self._own(screenshotPortal.PORTAL_NAME)
		self._own(screenshotPortal.DISPLAY_CONFIG_NAME)
		ready.set()
		self._loop.run()

	def _screenshot(self, connection, sender, path, interface, method, params, invocation):
		parent, options = params.unpack()
		self.requests.append((parent, options))
		requestPath = "%s/%s/%s" % (
			screenshotPortal.REQUEST_PATH_PREFIX,
			sender.lstrip(":").replace(".", "_"),
			options["handle_token"],
		)
		invocation.return_value(GLib.Variant("(o)", (requestPath,)))
		results = {}
		if self.response == 0:
			name = os.path.join(self.directory, "Screenshot from now.png")
			png(name)
			self.files.append(name)
			results["uri"] = GLib.Variant("s", "file://" + name.replace(" ", "%20"))
		connection.emit_signal(
			sender, requestPath, screenshotPortal.REQUEST_INTERFACE, "Response",
			GLib.Variant("(ua{sv})", (self.response, results)),
		)

	def _state(self, connection, sender, path, interface, method, params, invocation):
		spec = ("Virtual-1", "Linda", "Screen", "1")
		width, height = int(WIDTH), int(HEIGHT)
		modes = [
			("1024x768", 1024, 768, 60.0, 1.0, [1.0], {}),
			(f"{width}x{height}", width, height, 60.0, 1.0, [1.0, 2.0], {"is-current": GLib.Variant("b", True)}),
		]
		invocation.return_value(GLib.Variant(
			"(ua((ssss)a(siiddada{sv})a{sv})a(iiduba(ssss)a{sv})a{sv})",
			(
				1,
				[(spec, modes, {})],
				[(0, 0, self.scale, 0, True, [spec], {})],
				{"layout-mode": GLib.Variant("u", 1)},
			),
		))
'''


def run(tmpPath: Path, code: str, env: dict | None = None) -> harness.ChildResult:
	return harness.runChild(
		tmpPath,
		PRELUDE + textwrap.dedent(code),
		env={**(env or GNOME_WAYLAND), "SHOTS": str(tmpPath)},
	)


def test_anAreaInLogicalPixelsIsFoundInThePortalsPictureAndThePictureIsRemoved(tmp_path: Path):
	done = run(
		tmp_path,
		"""
		from linuxPlatform import screenBitmap

		desktop = Desktop(os.environ["SHOTS"])
		assert screenshotPortal.logicalDesktopSize() == (4, 2)
		# At 200%, the logical area from (1, 0), 2 by 2, is the picture's from (2, 0), 4 by 4.
		pixels = screenBitmap.ScreenBitmap(4, 4).capturePixels(1, 0, 2, 2)
		for y in range(4):
			for x in range(4):
				p = pixels[y][x]
				assert (p.rgbRed, p.rgbGreen, p.rgbBlue) == pixel(x + 2, y), (x, y, p.rgbRed, p.rgbGreen)
		# Past the desktop's edge is black.
		pixels = screenBitmap.ScreenBitmap(2, 2).capturePixels(4, 0, 1, 1)
		assert all(pixels[y][x].rgbRed == pixels[y][x].rgbGreen == 0 for y in range(2) for x in range(2))
		((parent, options),) = desktop.requests[:1]
		assert parent == ""
		assert options["interactive"] is False
		assert len(desktop.requests) == 2
		assert desktop.files and not any(os.path.exists(name) for name in desktop.files)
		""",
	)
	assert not done.problems(), done.problems()


def test_atAScaleOfOneThePictureIsTheDesktop(tmp_path: Path):
	done = run(
		tmp_path,
		"""
		desktop = Desktop(os.environ["SHOTS"], scale=1.0)
		shot = screenshotPortal.take()
		assert (shot.scaleX, shot.scaleY) == (1.0, 1.0)
		data, width, height = shot.crop(3, 1, 2, 2)
		assert (width, height) == (2, 2)
		assert tuple(data[2::-1]) == pixel(3, 1)
		""",
	)
	assert not done.problems(), done.problems()


def test_aRefusedScreenshotIsAFailedCaptureThatSaysWhy(tmp_path: Path):
	done = run(
		tmp_path,
		"""
		from linuxPlatform import NoLinuxImplementation, screenBitmap

		desktop = Desktop(os.environ["SHOTS"], response=2)
		try:
			screenBitmap.ScreenBitmap(2, 2).capturePixels(0, 0, 2, 2)
		except NoLinuxImplementation as e:
			assert "refused" in str(e), e
		else:
			raise AssertionError("a refused screenshot gave pixels")
		""",
	)
	assert done.noLinuxImplementation == ["screen capture"], done.noLinuxImplementation
	assert not done.problems(ignoring=("noLinuxImplementation",)), done.problems()


def test_noPortalIsAFailedCapture(tmp_path: Path):
	done = run(
		tmp_path,
		"""
		from linuxPlatform import NoLinuxImplementation, screenBitmap

		try:
			screenBitmap.ScreenBitmap(2, 2).capturePixels(0, 0, 2, 2)
		except NoLinuxImplementation as e:
			assert "does not answer" in str(e), e
		else:
			raise AssertionError("no portal gave pixels")
		""",
	)
	assert done.noLinuxImplementation == ["screen capture"], done.noLinuxImplementation
	assert not done.problems(ignoring=("noLinuxImplementation",)), done.problems()


def test_outsideGnomeAWaylandSessionIsNotReadForOcr(tmp_path: Path):
	done = run(
		tmp_path,
		"""
		from linuxPlatform import NoLinuxImplementation, screenBitmap

		desktop = Desktop(os.environ["SHOTS"])
		try:
			screenBitmap.ScreenBitmap(2, 2).capturePixels(0, 0, 2, 2)
		except NoLinuxImplementation:
			pass
		else:
			raise AssertionError("a Wayland session outside GNOME gave pixels")
		assert desktop.requests == []
		""",
		env=KDE_WAYLAND,
	)
	assert done.noLinuxImplementation == ["screen capture"], done.noLinuxImplementation
	assert not done.problems(ignoring=("noLinuxImplementation",)), done.problems()


OFFERED = """
import languageHandler

languageHandler.setLanguage("en")
import NVDAHelper  # noqa: F401
import globalCommands
import platformFeatures
from gui import settingsDialogs
from platformFeatures import Feature

result = {
	"supported": platformFeatures.isSupported(Feature.CONTENT_RECOGNITION),
	"panel": settingsDialogs.TesseractOcrPanel in settingsDialogs.NVDASettingsDialog.categoryClasses,
	"key": globalCommands.GlobalCommands._GlobalCommands__gestures.get("kb:NVDA+r"),
}
"""


def test_ocrIsOfferedInAGnomeWaylandSessionAndNotInAnother(tmp_path: Path):
	for name, env, offered in (("gnome", GNOME_WAYLAND, True), ("kde", KDE_WAYLAND, False)):
		(tmp_path / name).mkdir()
		done = harness.runChild(tmp_path / name, OFFERED, env=env)
		assert not done.problems(), done.problems()
		assert done.value["supported"] is offered, name
		assert done.value["panel"] is offered, name
		assert done.value["key"] == "recognizeWithTesseractOcr", name


PLACED = """
import languageHandler

languageHandler.setLanguage("en")
import NVDAHelper  # noqa: F401
import api
import ui
from contentRecog import recogUi
from linuxPlatform import pointer, shellWindows
import platformFeatures

spoken = []
ui.message = lambda text, *args, **kwargs: spoken.append(text)


class Nav:
	location = (10, 20, 30, 40)


class Recognizer:
	def validateObject(self, nav):
		return True

	def validateCaptureBounds(self, location):
		return True

	def getResizeFactor(self, width, height):
		return 1


started = []


class Result:
	def __init__(self, recognizer, imageInfo):
		started.append((imageInfo.screenLeft, imageInfo.screenTop, imageInfo.screenWidth, imageInfo.screenHeight))

	def start(self):
		pass

	def cancel(self):
		pass


api.getNavigatorObject = lambda: Nav()
api.getFocusObject = lambda: None
recogUi.RefreshableRecogResultNVDAObject = Result
pointer.navigatorScreenPoint = lambda obj, x, y: (x + 100, y + 200)
recogUi.recognizeNavigatorObject(Recognizer())
assert started == [(110, 220, 30, 40)], started


def nowhere(obj, x, y):
	raise LookupError("in no window GNOME Shell has")


pointer.navigatorScreenPoint = nowhere
recogUi._activeRecog = None
for available in (False, True):
	shellWindows.isAvailable = lambda: available
	recogUi.recognizeNavigatorObject(Recognizer())
assert len(started) == 1, started
assert spoken == ["Recognizing", platformFeatures.GNOME_EXTENSION_MESSAGE, "Content is not visible"], spoken
"""


def test_theNavigatorObjectIsRecognizedWhereItIsOnTheScreen(tmp_path: Path):
	done = harness.runChild(tmp_path, PLACED, env=GNOME_WAYLAND)
	assert not done.problems(), done.problems()
