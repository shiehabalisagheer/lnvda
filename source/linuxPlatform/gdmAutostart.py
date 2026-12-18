"""The machine-wide preference for starting Linda at the login screen: GDM's, LightDM's or SDDM's."""

import os
import shutil
import subprocess

try:
	from linuxPlatform.installPaths import gdmHelper
except ImportError:
	gdmHelper = None

_FLAG = "/etc/linda-gdm-enabled"
#: The unit systemd starts as the display manager, and the file Debian and Ubuntu name it in.
_DISPLAY_MANAGER_UNIT = "/etc/systemd/system/display-manager.service"
_DEFAULT_DISPLAY_MANAGER = "/etc/X11/default-display-manager"
#: The LightDM settings that run every greeter through Linda's wrapper.
_LIGHTDM_CONFIG = "/usr/share/lightdm/lightdm.conf.d/60-lnvda.conf"
#: The user service that SDDM's own user starts beside each greeter.
_SDDM_UNIT = "/usr/lib/systemd/user/linda-sddm.service"


def displayManager() -> str | None:
	"""gdm, lightdm or sddm, whichever this machine starts as its display manager, or None."""
	try:
		name = os.path.basename(os.readlink(_DISPLAY_MANAGER_UNIT)).removesuffix(".service")
	except OSError:
		try:
			with open(_DEFAULT_DISPLAY_MANAGER, encoding="utf-8") as handle:
				name = os.path.basename(handle.read().strip())
		except OSError:
			return None
	if name in ("gdm", "gdm3"):
		return "gdm"
	if name in ("lightdm", "sddm"):
		return name
	return None


def _lightdmReady() -> bool:
	wrapper = os.path.join(os.path.dirname(gdmHelper), "linda-lightdm-greeter")
	return os.path.isfile(_LIGHTDM_CONFIG) and os.access(wrapper, os.X_OK)


def _gnomeShellRunning() -> bool:
	from gi.repository import Gio, GLib

	bus = Gio.bus_get_sync(Gio.BusType.SESSION)
	(shellRunning,) = bus.call_sync(
		"org.freedesktop.DBus",
		"/org/freedesktop/DBus",
		"org.freedesktop.DBus",
		"NameHasOwner",
		GLib.Variant("(s)", ("org.gnome.Shell",)),
		None,
		Gio.DBusCallFlags.NONE,
		500,
		None,
	).unpack()
	return shellRunning


def isAvailable() -> bool:
	if not gdmHelper or not os.access(gdmHelper, os.X_OK):
		return False
	if not shutil.which("pkexec") or not shutil.which("pkaction"):
		return False
	from gi.repository import GLib

	try:
		manager = displayManager()
		if manager == "lightdm":
			# Desktops that LightDM starts bring their own polkit authentication agent.
			if not os.environ.get("XDG_CURRENT_DESKTOP") or not _lightdmReady():
				return False
		elif manager == "sddm":
			# So do the desktops that SDDM starts, Plasma among them.
			if not os.environ.get("XDG_CURRENT_DESKTOP") or not os.path.isfile(_SDDM_UNIT):
				return False
		# Polkit has no public query for a session's registered authentication agents.
		# Elsewhere show this only in GNOME Shell, which provides the agent for its desktop.
		elif "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") or not _gnomeShellRunning():
			return False
		policy = subprocess.run(
			["pkaction", "--action-id", "io.github.mudb0y.linda.gdm.configure"],
			capture_output=True,
			check=False,
			timeout=1,
		)
		if policy.returncode:
			return False
		guard = os.path.join(os.path.dirname(gdmHelper), "launch.py")
		return (
			subprocess.run(
				["/usr/bin/python3", "-ISB", guard, "--verify-layout"],
				capture_output=True,
				check=False,
				timeout=2,
			).returncode
			== 0
		)
	except (GLib.Error, OSError, subprocess.SubprocessError):
		return False


def isEnabled() -> bool:
	return os.path.isfile(_FLAG)


def setEnabled(enable: bool) -> None:
	if enable == isEnabled():
		return
	if not gdmHelper:
		raise OSError("the LNVDA login screen settings helper is missing")
	subprocess.run(
		["pkexec", "--disable-internal-agent", gdmHelper, "enable" if enable else "disable"], check=True
	)
	if enable != isEnabled():
		raise OSError("the LNVDA login screen settings helper did not update the preference")
