"""A GTK 3 window with a focused button, whose click is printed, for OCR to read and click.

With "dark", the window has GTK's dark theme, and with "arabic" the button's words are Arabic. Run inside the rig only. It prints "ready" once shown.
"""

import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk


def clicked(_button: Gtk.Button) -> None:
	print("clicked", flush=True)


if "dark" in sys.argv[1:]:
	Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
window = Gtk.Window(title="Recognition window")
window.move(100, 100)
ARABIC = "تنزيل التقرير السنوي"
button = Gtk.Button(label=ARABIC if "arabic" in sys.argv[1:] else "Download the quarterly report")
button.set_size_request(320, 60)
if "arabic" in sys.argv[1:]:
	# Arabic's dots are a few pixels at the default size, which Tesseract misreads: a larger size, as
	# a heading would have, is what this reads.
	css = Gtk.CssProvider()
	css.load_from_data(b"button { font-size: 18pt; }")
	button.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
button.connect("clicked", clicked)
window.add(button)
window.connect("destroy", Gtk.main_quit)
window.show_all()
button.grab_focus()
GLib.idle_add(lambda: print("ready", flush=True))
Gtk.main()
