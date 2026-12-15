"""NVDA's magnifier commands on GNOME: they drive GNOME Shell's own zoom through its GSettings keys, which
the test reads back on GLib's memory backend with the schemas of gsettings-desktop-schemas, and outside
GNOME, or without those schemas, they say why nothing happens.

GNOME Shell itself is not in the rig: that it zooms when the keys change is GNOME's part.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeZoom.py
"""

import os
from pathlib import Path

import harness

GESTURES = {
	"kb:nvda+shift+w": "toggleMagnifier",
	"kb:nvda+shift+=": "zoomIn",
	"kb:nvda+shift+-": "zoomOut",
	"kb:nvda+shift+i": "cycleFilters",
}

#: Runs the commands, by their names in the code's list of steps, and gives what each said and GNOME's keys.
RUN = r"""
import languageHandler

languageHandler.setLanguage("en")
import NVDAHelper  # noqa: F401
import globalCommands
import inputCore
import ui
from gi.repository import Gio

said = []
ui.message = lambda text, *args, **kwargs: said.append(text)
commands = globalCommands.commands


def keys():
	source = Gio.SettingsSchemaSource.get_default()
	if source is None or source.lookup("org.gnome.desktop.a11y.magnifier", True) is None:
		return None
	apps = Gio.Settings.new("org.gnome.desktop.a11y.applications")
	mag = Gio.Settings.new("org.gnome.desktop.a11y.magnifier")
	return {
		"enabled": apps.get_boolean("screen-magnifier-enabled"),
		"factor": mag.get_double("mag-factor"),
		"invert": mag.get_boolean("invert-lightness"),
		"saturation": mag.get_double("color-saturation"),
		"tracking": [mag.get_string(k) for k in ("focus-tracking", "caret-tracking", "mouse-tracking")],
	}


steps = []
for name in STEPS:
	said.clear()
	getattr(commands, f"script_{name}")(None)
	steps.append([name, list(said), keys()])
result = {
	"steps": steps,
	"gestures": {
		g: getattr(commands._gestureMap.get(inputCore.normalizeGestureIdentifier(g)), "__name__", None)
		for g in GESTURES
	},
}
"""


def run(tmpPath: Path, steps: list[str], env: dict[str, str | None]) -> harness.ChildResult:
	code = f"STEPS = {steps!r}\nGESTURES = {list(GESTURES)!r}\n" + RUN
	return harness.runChild(tmpPath, code, env={"GSETTINGS_BACKEND": "memory", **env})


GNOME = {"XDG_CURRENT_DESKTOP": "GNOME"}


def test_theCommandsDriveGnomesZoom(tmp_path: Path):
	done = run(
		tmp_path,
		[
			"zoomOut",
			"zoomIn",
			"zoomIn",
			"zoomIn",
			"zoomOut",
			"toggleMagnifier",
			"toggleMagnifier",
			"cycleFilters",
			"cycleFilters",
			"cycleFilters",
			"cycleTrackingModes",
			"cycleTrackingModes",
		],
		GNOME,
	)
	done.assertClean()
	steps = done.value["steps"]
	centered = ["centered"] * 3
	proportional = ["proportional"] * 3
	# GNOME's defaults: the caret centered, the focus and the pointer proportional.
	defaults = ["proportional", "centered", "proportional"]
	off = {"enabled": False, "factor": 2.0, "invert": False, "saturation": 1.0, "tracking": defaults}
	assert steps[0] == ["zoomOut", ["Magnifier off"], off]
	# GNOME's zoom starts at 2x: turned on, that is the first step in.
	assert steps[1] == ["zoomIn", ["2x"], {**off, "enabled": True}]
	assert steps[2] == ["zoomIn", ["3x"], {**off, "enabled": True, "factor": 3.0}]
	assert steps[3] == ["zoomIn", ["4x"], {**off, "enabled": True, "factor": 4.0}]
	assert steps[4] == ["zoomOut", ["3x"], {**off, "enabled": True, "factor": 3.0}]
	assert steps[5] == ["toggleMagnifier", ["Magnifier off"], {**off, "factor": 3.0}]
	assert steps[6] == ["toggleMagnifier", ["Magnifier on, 3x"], {**off, "enabled": True, "factor": 3.0}]
	on = {**off, "enabled": True, "factor": 3.0}
	assert steps[7] == ["cycleFilters", ["Grayscale"], {**on, "saturation": 0.0}]
	assert steps[8] == ["cycleFilters", ["Inverted colors"], {**on, "invert": True}]
	assert steps[9] == ["cycleFilters", ["Normal colors"], on]
	assert steps[10] == ["cycleTrackingModes", ["Center tracking"], {**on, "tracking": centered}]
	assert steps[11] == ["cycleTrackingModes", ["Relative tracking"], {**on, "tracking": proportional}]
	assert done.value["gestures"] == {g: f"script_{name}" for g, name in GESTURES.items()}


def test_zoomStopsAtGnomesLimitsAndStepsByAHalfBelowTwo(tmp_path: Path):
	done = run(tmp_path, ["zoomIn"] + ["zoomOut"] * 3 + ["zoomIn"] * 15, GNOME)
	done.assertClean()
	said = [spoken for _, spoken, _ in done.value["steps"]]
	assert said == [
		["2x"],
		["1.5x"],
		["1x"],
		["1x"],
		["1.5x"],
		["2x"],
		["3x"],
		["4x"],
		["5x"],
		["6x"],
		["8x"],
		["10x"],
		["12x"],
		["16x"],
		["20x"],
		["24x"],
		["32x"],
		["32x"],
		["32x"],
	]


def test_outsideGnomeTheCommandsSayWhy(tmp_path: Path):
	done = run(tmp_path, ["toggleMagnifier", "zoomIn", "cycleFilters"], {"XDG_CURRENT_DESKTOP": "KDE"})
	done.assertClean()
	message = "The magnifier works only in GNOME, through GNOME's own zoom"
	for name, said, keys in done.value["steps"]:
		assert said == [message], name
		assert keys is None or keys["enabled"] is False, name


def test_gnomeWithoutItsSchemasSaysSo(tmp_path: Path):
	dataDirs = ":".join(
		d for d in os.environ["XDG_DATA_DIRS"].split(":") if "gsettings-desktop-schemas" not in d
	)
	done = run(tmp_path, ["toggleMagnifier", "zoomIn"], {**GNOME, "XDG_DATA_DIRS": dataDirs})
	done.assertClean()
	assert done.value["steps"] == [
		["toggleMagnifier", ["GNOME's magnifier settings are not installed"], None],
		["zoomIn", ["GNOME's magnifier settings are not installed"], None],
	]
