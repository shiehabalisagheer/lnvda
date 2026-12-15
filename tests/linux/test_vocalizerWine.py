"""Windows speech engines through Wine: linuxPlatform/vocalizerWine.py gives a Vocalizer Expressive 2
driver's ve2 package a stand-in whose calls linda_ve_host64.exe makes in Wine, when the speech setting
windowsEnginesThroughWine is on, which it is not by default.

The engine here is fixtures/fakeVocalizer: Windows libraries of the test's own, built as ve.dll,
vplatform.dll and msvcr110.dll, with the functions the host calls, and a veTypes.py with the add-on's
layout. The real engine and its voices are the user's to install and are not in the rig.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_vocalizerWine.py
"""

import os
import shutil
import subprocess
from pathlib import Path

import harness
import pytest
import wineRig

FIXTURE = harness.HERE / "fixtures" / "fakeVocalizer"


@pytest.fixture(scope="module")
def engine(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
	"""The host program, a driver package whose ve2 holds the stand-in engine, a voice directory, and a
	Wine prefix made once for the module."""
	for tool in ("make", "wine", "wineboot", "x86_64-w64-mingw32-gcc"):
		assert shutil.which(tool), f"{tool} must be on PATH inside rig"
	root = tmp_path_factory.mktemp("vocalizer")
	build = root / "build"
	made = subprocess.run(
		[
			"make",
			"-C",
			str(harness.ROOT / "wine" / "synthhost"),
			f"BUILD_DIR={build}",
			f"MCFGTHREAD_LIBDIR_64={os.environ.get('LINDA_MINGW64_MCFGTHREAD_LIB', '')}",
			"all",
		],
		capture_output=True,
		text=True,
		timeout=180,
		check=False,
	)
	assert made.returncode == 0, f"{made.stdout}\n{made.stderr}"
	ve2 = root / "drivers" / "fakeVocalizer" / "ve2"
	lib = ve2 / "lib" / "AMD64"
	lib.mkdir(parents=True)
	(ve2 / "common").mkdir()
	(ve2.parent / "__init__.py").write_text("", encoding="utf-8")
	# The add-on's own package loads Windows libraries; here, importing it at all says the stand-in was not used.
	(ve2 / "__init__.py").write_text('raise ImportError("the Windows ve2 package")\n', encoding="utf-8")
	for name in ("veTypes.py", "languages.py"):
		shutil.copy(FIXTURE / name, ve2 / name)
	flags = ["-shared", "-O2", "-Wall", "-Wextra", "-Werror", "-static-libgcc", "-DUNICODE", "-D_UNICODE"]
	if os.environ.get("LINDA_MINGW64_MCFGTHREAD_LIB"):
		flags += ["-L", os.environ["LINDA_MINGW64_MCFGTHREAD_LIB"]]
	for dll, define in (
		("ve.dll", []),
		("vplatform.dll", ["-DFAKE_VPLATFORM"]),
		("msvcr110.dll", ["-DFAKE_MSVCR"]),
	):
		compiled = subprocess.run(
			["x86_64-w64-mingw32-gcc", *flags, *define, "-o", str(lib / dll), str(FIXTURE / "fakeVe.c")],
			capture_output=True,
			text=True,
			timeout=60,
			check=False,
		)
		assert compiled.returncode == 0, compiled.stderr
	voice = root / "voice"
	voice.mkdir()
	(voice / "fakevoice").write_text("", encoding="utf-8")
	prefix = root / "prefix"
	env = {**os.environ, **wineRig.WINE_ENV_DEFAULTS, "WINEPREFIX": str(prefix)}
	boot = subprocess.run(
		["wineboot", "--init"], env=env, capture_output=True, text=True, timeout=120, check=False
	)
	assert boot.returncode == 0, f"wineboot failed:\n{boot.stdout}\n{boot.stderr}"
	yield {
		"host": str(build / "bin" / "linda_ve_host64.exe"),
		"drivers": str(ve2.parent.parent),
		"voice": str(voice),
		"prefix": str(prefix),
	}
	subprocess.run(["wineserver", "-k"], env=env, capture_output=True, timeout=15, check=False)


def run(tmpPath: Path, engine: dict[str, str], code: str) -> harness.ChildResult:
	prelude = f"""
		import sys

		# core.main's first import after config; entering NVDA's import cycle anywhere else fails.
		import NVDAHelper  # noqa: F401
		import config
		import synthDrivers
		from linuxPlatform import vocalizerWine

		ENGINE = {engine!r}
		synthDrivers.__path__.append(ENGINE["drivers"])
	"""
	return harness.runChild(
		tmpPath,
		prelude + code,
		env={
			"LINDA_VE_HOST": engine["host"],
			"LINDA_VE_WINEPREFIX": engine["prefix"],
			"WINEDEBUG": "-all",
		},
		timeout=240,
	)


def test_offByDefaultTheDriversOwnPackageIsImported(tmp_path: Path, engine: dict[str, str]):
	done = run(
		tmp_path,
		engine,
		"""
		import synthDriverHandler

		default = config.conf["speech"]["windowsEnginesThroughWine"]
		synthDriverHandler._applyWindowsEngines()
		try:
			import synthDrivers.fakeVocalizer.ve2  # noqa: F401
			imported = "stand-in"
		except ImportError as error:
			imported = str(error)
		result = {"default": default, "imported": imported}
		""",
	)
	done.assertClean()
	assert done.value == {"default": False, "imported": "the Windows ve2 package"}


def test_theEngineSpeaksThroughWine(tmp_path: Path, engine: dict[str, str]):
	done = run(
		tmp_path,
		engine,
		"""
		import ctypes
		import threading

		import synthDriverHandler

		config.conf["speech"]["windowsEnginesThroughWine"] = True
		synthDriverHandler._applyWindowsEngines()
		from synthDrivers.fakeVocalizer import ve2

		result = {}
		# Without a voice the engine does not start, and the driver's check says so.
		with ve2.preOpenVocalizer([]) as started:
			result["withoutVoice"] = started
		ve2.initialize([ENGINE["voice"]])
		version = ve2.getProductVersion()
		result["version"] = [version.major, version.minor, version.maint]
		languages = ve2.getLanguageList()
		result["languages"] = [(l.szLanguage.decode(), ve2.getLocaleNameFromTLW(l.szLanguageTLW.decode())) for l in languages]
		result["voices"] = [v.szVoiceName.decode() for v in ve2.getVoiceList(languages[0].szLanguage)]
		result["models"] = ve2.getSpeechDBList("Arabic", "Maged")

		heard = []
		marks = []
		during = []

		def callback(instance, userData, message):
			out = ctypes.cast(message.contents.pParam, ctypes.POINTER(ve2.VE_OUTDATA))
			if message.contents.eMessage == ve2.VE_MSG_OUTBUFREQ:
				out.contents.pOutPcmBuf = ctypes.cast(pcm, ctypes.c_void_p)
				out.contents.cntPcmBufLen = len(pcm)
				out.contents.pMrkList = ctypes.cast(markBuffer, ctypes.POINTER(ve2.VE_MARKINFO))
				out.contents.cntMrkListLen = ctypes.sizeof(markBuffer)
			elif message.contents.eMessage == ve2.VE_MSG_OUTBUFDONE:
				heard.append(ctypes.string_at(out.contents.pOutPcmBuf, out.contents.cntPcmBufLen))
				for i in range(out.contents.cntMrkListLen):
					mark = out.contents.pMrkList[i]
					marks.append([mark.eMrkType, mark.ulMrkId, mark.cntSrcPos, mark.szPromptID])
				if len(heard) == 1:
					# A call from another thread while speech runs is answered, as on Windows.
					asker = threading.Thread(
						target=lambda: during.append(ve2.getParamList(instance, (ve2.VE_PARAM_SPEECHRATE, int))),
					)
					asker.start()
					asker.join(20)
			return ve2.NUAN_OK

		pcm = (ctypes.c_byte * 8192)()
		markBuffer = (ve2.VE_MARKINFO * 100)()
		notify = ve2.VE_CBOUTNOTIFY(callback)
		instance, voice = ve2.open(None, notify)
		# As in the add-on, a voice the engine chose comes back as its bytes.
		result["voice"] = [type(voice).__name__, voice.decode()]
		ve2.setParamList(instance, (ve2.VE_PARAM_SPEECHRATE, 150))
		result["params"] = ve2.getParamList(instance, (ve2.VE_PARAM_VOICE, str), (ve2.VE_PARAM_SPEECHRATE, int))
		loaded = ve2.resourceLoad("application/edct-bin-dictionary", b"\\x2aDICT", instance)
		result["resource"] = [loaded.pHandleData, loaded.u32Check]
		ve2.processText2Speech(instance, "مرحبا بك")
		text = "مرحبا بك".encode()
		result["heard"] = [list(h) == [(i + n) & 0xFF for i in range(len(h))] for n, h in enumerate(heard)]
		result["lengths"] = [len(h) for h in heard]
		result["textLength"] = len(text)
		result["marks"] = marks
		result["during"] = during

		stopped = []

		def stopping(instance, userData, message):
			if message.contents.eMessage == ve2.VE_MSG_OUTBUFDONE:
				stopped.append(1)
				return ve2.NUAN_E_TTS_USERSTOP
			return callback(instance, userData, message)

		stopNotify = ve2.VE_CBOUTNOTIFY(stopping)
		other, _ = ve2.open("Maged", stopNotify)
		ve2.processText2Speech(other, "stop me")
		result["stoppedAfter"] = len(stopped)
		ve2.close(other)
		ve2.close(instance)
		ve2.terminate()

		config.conf["speech"]["windowsEnginesThroughWine"] = False
		synthDriverHandler._applyWindowsEngines()
		result["offAgain"] = "synthDrivers.fakeVocalizer" in sys.modules
		""",
	)
	done.assertClean()
	value = done.value
	assert value["withoutVoice"] is False
	assert value["version"] == [2, 2, 0]
	assert value["languages"] == [["Arabic", "ar"]]
	assert value["voices"] == ["Maged"]
	assert value["models"] == ["premium-high"]
	assert value["voice"] == ["bytes", "Maged"]
	assert value["params"] == ["Maged", 150]
	assert value["resource"] == [5, 0x2A]
	assert value["heard"] == [True, True, True]
	assert value["lengths"] == [value["textLength"], value["textLength"] // 2, value["textLength"] // 2]
	assert value["marks"] == [[0x8, n, n - 1, None] for n in (1, 2, 3)]
	assert value["during"] == [[150]]
	assert value["stoppedAfter"] == 1
	assert value["offAgain"] is False


def test_theInstalledHostAndAMissingWine(tmp_path: Path):
	"""Without the Wine bridge the package puts the host where the bridge's files would be, and with no
	Wine the setting says so instead of offering nothing."""
	libDir = tmp_path / "lib"
	(libDir / "wine" / "bin").mkdir(parents=True)
	(libDir / "wine" / "bin" / "linda_ve_host64.exe").write_bytes(b"MZ")
	noWine = tmp_path / "bin"
	noWine.mkdir()
	done = harness.runChild(
		tmp_path,
		"""
		from linuxPlatform import vocalizerWine

		result = {"host": str(vocalizerWine.findHost()), "reason": vocalizerWine.unavailableReason()}
		""",
		env={
			"LINDA_VE_HOST": "",
			"LINDA_WINE_DIR": str(tmp_path / "none"),
			"LINDA_WINE_BIN_DIR": "",
			"LINDA_LIB_DIR": str(libDir),
			"LINDA_VE_WINEPREFIX": str(tmp_path / "prefix"),
			"WINELOADER": "",
			"PATH": str(noWine),
		},
	)
	done.assertClean()
	assert done.value == {
		"host": str(libDir / "wine" / "bin" / "linda_ve_host64.exe"),
		"reason": "Wine is not installed. On Ubuntu, install it with: sudo apt install wine",
	}
