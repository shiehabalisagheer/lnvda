"""Checks an installed LNVDA package on the Python it runs on: every module of LNVDA's imports, but
for the Windows-only ones that LNVDA keeps from NVDA and never loads, which may fail only because a
Windows module is missing.

	/usr/bin/python3.12 -I -B packaging/ubuntu/check-installed.py [APP_DIR]
"""

import gettext
import importlib
import os
import sys
import tempfile

#: Modules only NVDA's Windows code has, which the Windows-only app modules import.
WINDOWS_ONLY = {
	"UIAHandler",
	"comtypes",
	"displayModel",
	"objbase",
	"oleacc",
	"winVersion",
	"NVDAObjects.IAccessible",
	"NVDAObjects.UIA",
	"NVDAObjects.window",
	"NVDAObjects.inputComposition",
	"winAPI.types",
	"winBindings.kernel32",
}
#: Modules that only building the documentation and its translations uses, and not LNVDA.
BUILD_ONLY = {"md2html", "markdownTranslate"}


def main() -> int:
	app = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/linda"
	sys.path.insert(0, app)
	os.chdir(app)
	from linuxPlatform import bootstrap

	bootstrap.install()
	gettext.NullTranslations().install(names=["pgettext", "npgettext", "ngettext"])
	import globalVars

	globalVars.appDir = app
	globalVars.appPid = os.getpid()
	globalVars.appArgs.configPath = tempfile.mkdtemp()
	import config

	config.initialize()
	# As core.main enters NVDA's import cycle.
	import NVDAHelper  # noqa: F401, I001
	import languageHandler

	languageHandler.setLanguage("en")
	failed: dict[str, str] = {}
	checked = 0
	for root, dirs, files in os.walk(app):
		dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "locale"))
		for name in sorted(files):
			if not name.endswith(".py") or name in ("linda.py", "nvda.pyw"):
				continue
			module = os.path.relpath(os.path.join(root, name), app)[:-3].replace(os.sep, ".")
			module = module.removesuffix(".__init__")
			if module in BUILD_ONLY:
				continue
			checked += 1
			try:
				importlib.import_module(module)
			except ModuleNotFoundError as e:
				if e.name not in WINDOWS_ONLY:
					failed[module] = f"{type(e).__name__}: {e}"
			except BaseException as e:  # noqa: BLE001
				failed[module] = f"{type(e).__name__}: {e}"
	for module, error in sorted(failed.items()):
		print(f"{module}: {error}")
	print(f"{checked} modules, {len(failed)} failed to import on Python {sys.version.split()[0]}")
	return 1 if failed else 0


if __name__ == "__main__":
	sys.exit(main())
