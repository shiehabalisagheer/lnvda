# A part of LNVDA
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Portable copies of LNVDA, as NVDA makes them: a folder that runs from wherever it is, such as a USB
stick, without being installed, and keeps its settings inside it.

A copy is made from the one the Ubuntu package installed, or from another portable copy, since
those carry their own Python: Tools > Create portable copy, or, for a release, this module run as a
script on the package's unpacked files. The folder holds

	lnvda       the command that starts it, with lnvda say and every other option
	python/     the Python LNVDA runs on
	modules/    the Python modules LNVDA brings
	app/        LNVDA itself
	lib/        its native libraries
	locale/     its translations
	doc/        its documentation and licences
	userConfig/ its settings, as -c names them

It uses the computer's own GTK, AT-SPI, PipeWire, eSpeak NG and liblouis, which every Ubuntu
desktop has. What needs a system service is not in it: in a Wayland session its keys need linda-keyd
installed on the computer, and the login screen needs the installed package.
"""

import argparse
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

#: Set by a portable copy's command to the copy's folder.
PORTABLE_VARIABLE = "LINDA_PORTABLE"
#: The folder in a portable copy that holds its settings.
USER_CONFIG = "userConfig"
#: The command in a portable copy.
COMMAND = "lnvda"
#: The translations LNVDA's own text is in.
TEXT_DOMAIN = "linda.mo"

LAUNCHER = """#!/bin/sh
# Starts this portable copy of LNVDA, with its settings in userConfig beside this file.
here=$(dirname "$(readlink -f "$0")")
export LINDA_PORTABLE="$here"
export LINDA_DATA_DIRS="$here/app"
export LINDA_LIB_DIR="$here/lib"
export LINDA_PRIVATE_MODULES_DIR="$here/modules"
export LINDA_LOCALE_DIR="$here/locale"
export LINDA_CLDR_DIR="$here/app/cldr"
export LINDA_DOC_DIR="$here/doc"
exec "$here/python/bin/{python}" -I -B "$here/app/linda.py" "$@"
"""


@dataclass(frozen=True)
class Sources:
	"""Where the pieces of a copy are."""

	#: The Python's prefix, holding bin/pythonX.Y and lib/pythonX.Y.
	python: Path
	#: The interpreter's file name in python/bin.
	interpreter: str
	modules: Path | None
	app: Path
	libs: Path
	locale: Path | None
	docs: Path | None


def portableDir() -> Path | None:
	"""The folder of the portable copy that is running, if this is one."""
	folder = os.environ.get(PORTABLE_VARIABLE)
	return Path(folder) if folder else None


def withPortableConfig(arguments: list[str], folder: Path, standalone: tuple[str, ...] = ()) -> list[str]:
	"""The command line of a portable copy with its own settings named, unless it names others.

	:param standalone: The options that take no other argument and start no screen reader.
	"""
	if {"-c", "--config-path", "--factory"} & set(arguments) or any(
		a.startswith("--config-path=") for a in arguments
	):
		return arguments
	config = str(folder / USER_CONFIG)
	if arguments[:1] == ["say"]:
		if not (folder / USER_CONFIG / "nvda.ini").is_file():
			# A new copy has no settings yet, and say reads them only from a configuration that has some.
			return ["say", "--factory", *arguments[1:]]
		return ["say", "--config-path", config, *arguments[1:]]
	if len(arguments) == 1 and arguments[0] in standalone:
		return arguments
	return ["--config-path", config, *arguments]


def _isCopyable(python: Path, interpreter: str) -> bool:
	return (
		not str(python).startswith("/nix/store/")
		and (python / "bin" / interpreter).is_file()
		and (python / "lib" / interpreter / "os.py").is_file()
	)


def runningSources() -> Sources | None:
	"""Where the running copy's pieces are, if a portable copy can be made from it."""
	from linuxPlatform import installSettings

	python = Path(sys.base_prefix)
	interpreter = f"python{sys.version_info.major}.{sys.version_info.minor}"
	dataDirs = installSettings.get("LINDA_DATA_DIRS")
	libs = installSettings.get("LINDA_LIB_DIR")
	if not dataDirs or not libs or not _isCopyable(python, interpreter):
		return None
	app = Path(dataDirs.split(os.pathsep)[0])
	if not (app / "linda.py").is_file():
		return None

	def optional(variable: str) -> Path | None:
		value = installSettings.get(variable)
		return Path(value) if value and os.path.isdir(value) else None

	return Sources(
		python=python,
		interpreter=interpreter,
		modules=optional("LINDA_PRIVATE_MODULES_DIR"),
		app=app,
		libs=Path(libs),
		locale=optional("LINDA_LOCALE_DIR"),
		docs=optional("LINDA_DOC_DIR"),
	)


def sourcesUnder(root: Path) -> Sources:
	"""Where the pieces are in the Ubuntu package's files unpacked under root."""
	python = root / "usr/lib/lnvda"
	interpreters = sorted(p.name for p in (python / "bin").glob("python3.*"))
	if not interpreters:
		raise FileNotFoundError(f"no Python in {python / 'bin'}")
	libs = sorted((root / "usr/lib").glob("*-linux-gnu/linda"))
	if not libs:
		raise FileNotFoundError(f"no native libraries under {root / 'usr/lib'}")
	return Sources(
		python=python,
		interpreter=interpreters[-1],
		modules=python / "python",
		app=root / "usr/share/linda",
		libs=libs[0],
		locale=root / "usr/share/locale",
		docs=root / "usr/share/doc/linda",
	)


def create(sources: Sources, folder: Path, userConfig: Path | None = None) -> Path:
	"""Makes a portable copy in folder, which must be empty or not yet exist.

	:param userConfig: Settings to copy into it; otherwise it starts with none.
	:return: The copy's command.
	:raise FileExistsError: if folder holds anything.
	"""
	folder.mkdir(parents=True, exist_ok=True)
	if any(folder.iterdir()):
		raise FileExistsError(f"{folder} is not empty")
	# The Python's own modules, without the private modules when they are kept inside its prefix.
	ignore = shutil.ignore_patterns("__pycache__")
	pythonDir = folder / "python"
	(pythonDir / "bin").mkdir(parents=True)
	shutil.copy2(sources.python / "bin" / sources.interpreter, pythonDir / "bin" / sources.interpreter)
	shutil.copytree(sources.python / "lib", pythonDir / "lib", symlinks=True, ignore=ignore)
	if sources.modules is not None:
		shutil.copytree(sources.modules, folder / "modules", symlinks=True, ignore=ignore)
	shutil.copytree(sources.app, folder / "app", symlinks=True, ignore=ignore)
	shutil.copytree(sources.libs, folder / "lib", symlinks=True)
	if sources.locale is not None:
		for translation in sources.locale.glob(f"*/LC_MESSAGES/{TEXT_DOMAIN}"):
			target = folder / "locale" / translation.relative_to(sources.locale)
			target.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(translation, target)
	if sources.docs is not None:
		shutil.copytree(sources.docs, folder / "doc", symlinks=True)
	if userConfig is not None and userConfig.is_dir():
		shutil.copytree(userConfig, folder / USER_CONFIG, symlinks=True, ignore=ignore)
	else:
		(folder / USER_CONFIG).mkdir()
	command = folder / COMMAND
	command.write_text(LAUNCHER.format(python=sources.interpreter), encoding="utf-8")
	command.chmod(0o755)
	return command


def showCreateGui(parent) -> None:
	"""Asks for a folder and whether to bring the settings, then makes a portable copy there."""
	import threading

	import gui
	import wx
	from logHandler import log
	from NVDAState import WritePaths

	sources = runningSources()
	if sources is None:
		return
	with wx.DirDialog(
		parent,
		# Translators: The title of the dialog that chooses where a portable copy of LNVDA is made.
		_("Choose an empty folder for the portable copy"),
		style=wx.DD_DEFAULT_STYLE,
	) as dialog:
		if dialog.ShowModal() != wx.ID_OK:
			return
		folder = Path(dialog.GetPath())
	copySettings = (
		gui.messageBox(
			# Translators: Asks whether a new portable copy of LNVDA gets the user's settings and add-ons.
			_("Copy your current settings and add-ons into the portable copy?"),
			# Translators: The title of the dialog that makes a portable copy of LNVDA.
			_("Create Portable NVDA"),
			wx.YES_NO | wx.ICON_QUESTION,
		)
		== wx.YES
	)
	progress = gui.IndeterminateProgressDialog(
		gui.mainFrame,
		# Translators: The title of the dialog that makes a portable copy of LNVDA.
		_("Create Portable NVDA"),
		# Translators: The message displayed while a portable copy of NVDA is being created.
		_("Please wait while a portable copy of NVDA is created."),
	)

	def work() -> None:
		try:
			command = create(sources, folder, Path(WritePaths.configDir) if copySettings else None)
		except Exception as error:  # noqa: BLE001 - whatever stops it is reported to the user.
			log.debugWarning("Could not make a portable copy", exc_info=True)
			wx.CallAfter(finish, None, error)
			return
		wx.CallAfter(finish, command, None)

	def finish(command: Path | None, error: Exception | None) -> None:
		progress.done()
		if command is None:
			gui.messageBox(
				# Translators: Shown when a portable copy of LNVDA could not be made. {error} says why.
				_("The portable copy could not be made: {error}").format(error=error),
				# Translators: The title of an error message dialog.
				_("Error"),
				wx.OK | wx.ICON_ERROR,
			)
			return
		gui.messageBox(
			# Translators: Shown when a portable copy of LNVDA has been made. {command} is the command
			# that starts it.
			_("The portable copy is ready. Start it with {command}").format(command=command),
			# Translators: The title of the dialog that makes a portable copy of LNVDA.
			_("Create Portable NVDA"),
			wx.OK | wx.ICON_INFORMATION,
		)

	threading.Thread(target=work, name="LNVDA portable copy", daemon=True).start()


def main(arguments: list[str]) -> int:
	parser = argparse.ArgumentParser(
		description="Make a portable copy of LNVDA from the Ubuntu package's files unpacked under ROOT.",
	)
	parser.add_argument("root", type=Path)
	parser.add_argument("folder", type=Path)
	options = parser.parse_args(arguments)
	print(create(sourcesUnder(options.root), options.folder))
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
