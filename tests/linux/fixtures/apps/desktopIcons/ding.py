"""A stand-in for the desktop icons of Ubuntu 26.10, where Desktop Icons NG (DING) is built on GTK 4.

Each icon is laid out as the extension lays it out: a container in a Gtk.Fixed, holding the icon's
picture, its label, and an empty focusable box with GTK's label role, named "Home Folder" or
"notes.txt File", which takes the focus. Down and Up move the focus from icon to icon, as the extension
does. The file is named ding.py so that LNVDA serves it with the extension's app module, as it serves
ding.js. It prints "ready" once the first icon has the focus, and quits when its input closes.
"""

import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

ICONS = (
	("Home", "Home Folder"),
	("Projects", "Projects Folder"),
	("notes.txt", "notes.txt File"),
	("report.txt", "report.txt File"),
)
KEY_DOWN = (0xFF54, 0xFF53)
KEY_UP = (0xFF52, 0xFF51)


def build(app: Gtk.Application) -> None:
	window = Gtk.ApplicationWindow(application=app, title="DING 1", default_width=800, default_height=600)
	grid = Gtk.Fixed()
	window.set_child(grid)
	icons = []
	for index, (label, name) in enumerate(ICONS):
		container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
		container.append(Gtk.Picture())
		labels = Gtk.Box()
		labels.append(Gtk.Label(label=" \n "))
		labels.append(Gtk.Label(label=label))
		labels.set_layout_manager(Gtk.BinLayout())
		container.append(labels)
		icon = Gtk.Box(focusable=True, can_focus=True, accessible_role=Gtk.AccessibleRole.LABEL)
		icon.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION], [name, ""])
		container.append(icon)
		grid.put(container, 20, 20 + index * 120)
		icons.append(icon)
	at = [0]
	keys = Gtk.EventControllerKey()

	def pressed(_controller, keyval, _code, _state) -> bool:
		if keyval in KEY_DOWN:
			at[0] = min(at[0] + 1, len(icons) - 1)
		elif keyval in KEY_UP:
			at[0] = max(at[0] - 1, 0)
		else:
			return False
		icons[at[0]].grab_focus()
		return True

	keys.connect("key-pressed", pressed)
	window.add_controller(keys)
	window.present()

	def ready() -> bool:
		icons[0].grab_focus()
		print("ready", flush=True)
		return False

	def input(_source, _condition) -> bool:
		if sys.stdin.readline():
			return True
		app.quit()
		return False

	GLib.timeout_add(500, ready)
	GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, input)


app = Gtk.Application(application_id="org.lnvda.DesktopIconsStandIn")
app.connect("activate", build)
app.run([])
