"""Runs the Vocalizer Expressive 2 add-on's speech engine through Wine, when the speech setting
"Offer Windows speech engines through Wine" is on. It is off by default: Wine starts a Windows process
beside LNVDA, which takes a moment the first time and adds a little delay to speech.

The add-on's driver (synthDrivers/vocalizer_expressive2) is Python, but the engine it drives is a pair
of Windows libraries, ve.dll and vplatform.dll, that its ``ve2`` package loads with ctypes. On Linux
that load fails, so the driver never passes its check and is not offered.

This module puts a stand-in for that ``ve2`` package in its place, without changing the add-on's files.
When a driver in the synthDrivers package imports a ``ve2`` package whose directory holds
``lib/AMD64/ve.dll``, the import finder installed here gives it a module with the same functions as the
add-on's own ``ve2/__init__.py``. Each function sends its call to linda_ve_host64.exe, a small Windows
program (wine/synthhost/ve_host.c) that runs in Wine, loads the add-on's libraries and calls them. The
add-on's own ``veTypes`` and ``languages`` modules are still imported from its directory, since the
stand-in's ``__path__`` is that directory, and the stand-in builds its results with the add-on's
ctypes structures, whose layout is the same in 64-bit Windows and 64-bit Linux.

The engine hands over audio by calling the driver's callback during ``processText2Speech``. Here the
host program sends each buffer of audio and its markers, and the stand-in calls the driver's callback
the way the engine would: first to ask for its buffers (VE_MSG_OUTBUFREQ), then, with the audio copied
into them, to say they are full (VE_MSG_OUTBUFDONE). What the callback returns goes back to the engine,
so the driver stops speech as it does on Windows.

The voices are not part of the driver's add-on: they come as separate vocalizer-expressive2-voice
add-ons, which the driver finds itself. Without one, the engine does not start, as on Windows.

The engine runs in a Wine prefix of its own, under Linda's state directory, made on first use.
"""

from __future__ import annotations

import ctypes
import importlib
import importlib.abc
import importlib.machinery
import os
import queue
import struct
import subprocess
import sys
import threading
from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

from logHandler import log

#: Names the host program directly, in place of the one beside Linda's other Wine binaries.
HOST_VARIABLE = "LINDA_VE_HOST"
HOST_NAME = "linda_ve_host64.exe"
#: Names the Wine prefix the engine runs in, in place of the one in Linda's state directory.
PREFIX_VARIABLE = "LINDA_VE_WINEPREFIX"

OP_LOAD = 1
OP_INIT = 2
OP_TERM = 3
OP_PRODUCT_VERSION = 4
OP_ADDITIONAL_INFO = 5
OP_LANGUAGES = 6
OP_VOICES = 7
OP_SPEECH_DBS = 8
OP_OPEN = 9
OP_CLOSE = 10
OP_SET_PARAMS = 11
OP_GET_PARAMS = 12
OP_RESOURCE_LOAD = 13
OP_SPEAK = 14
OP_EVENT_REPLY = 15
OP_EVENT = 0x40
OP_REPLY = 0x80

NUAN_OK = 0
NUAN_E_TTS_USERSTOP = 0x80000807
#: The host program's own failure: no Wine, a library that would not load, a request it could not read.
HOST_ERROR = 0xE0000001

VE_MSG_OUTBUFREQ = 0x00000008
VE_MSG_OUTBUFDONE = 0x00000010


def findHost() -> Path | None:
	"""Return the host program, or None if this installation has none."""
	if explicit := os.environ.get(HOST_VARIABLE, "").strip():
		path = Path(explicit)
		return path if path.is_file() else None
	from linuxPlatform.wine import paths

	assets = paths.resolveWineAssets()
	candidates = [assets.binDir / HOST_NAME] if assets is not None else []
	# Without the Wine bridge, the package installs the host alone, where the bridge's files would be.
	from linuxPlatform import installSettings

	if libDir := installSettings.get("LINDA_LIB_DIR"):
		candidates.append(Path(libDir) / "wine" / "bin" / HOST_NAME)
	return next((path for path in candidates if path.is_file()), None)


def unavailableReason() -> str | None:
	"""Why Windows speech engines cannot be offered here, in words for the user, or None if they can."""
	if findHost() is None:
		# Translators: Shown when Windows speech engines through Wine are turned on, but this
		# installation of LNVDA was built without the program that runs them.
		return _("This installation of LNVDA does not include the program that runs Windows speech engines.")
	from linuxPlatform.wine import setup

	try:
		setup.resolveRunner(_prefix())
	except FileNotFoundError:
		# Translators: Shown when Windows speech engines through Wine are turned on, but Wine is not installed.
		return _("Wine is not installed. On Ubuntu, install it with: sudo apt install wine")
	return None


def windowsPath(path: str | os.PathLike[str]) -> str:
	"""The path Wine's programs see for *path*: Wine's Z: drive is the root of the Linux file system."""
	return "Z:" + os.path.realpath(path).replace("/", "\\")


def _prefix() -> Path:
	if explicit := os.environ.get(PREFIX_VARIABLE, "").strip():
		return Path(explicit)
	from linuxPlatform import xdg

	return Path(xdg.userStateDir()) / "vocalizer-wine"


class HostError(RuntimeError):
	"""The host program could not be started, or stopped answering."""


class _Host:
	"""One running linda_ve_host64.exe, and the requests waiting for its answers."""

	def __init__(self, exe: Path) -> None:
		from linuxPlatform.wine import setup

		prefix = _prefix()
		runner = setup.resolveRunner(prefix)
		setup.ensurePrefixInitialized(prefix, runner)
		env = dict(os.environ)
		env["WINEPREFIX"] = str(prefix)
		env["WINELOADER"] = runner.wine
		if runner.wineserver:
			env["WINESERVER"] = runner.wineserver
		if runner.ldLibraryPath:
			existing = env.get("LD_LIBRARY_PATH", "")
			env["LD_LIBRARY_PATH"] = (
				f"{runner.ldLibraryPath}:{existing}" if existing else runner.ldLibraryPath
			)
		env.setdefault("WINEDEBUG", "-all")
		env.setdefault("WINEDLLOVERRIDES", "mscoree,mshtml=")
		self._process = subprocess.Popen(
			[runner.wine, str(exe)],
			stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			env=env,
			start_new_session=True,
		)
		self._writeLock = threading.Lock()
		self._pendingLock = threading.Lock()
		self._pending: dict[int, queue.SimpleQueue[tuple[int, bytes] | None]] = {}
		self._nextId = 1
		self._alive = True
		threading.Thread(target=self._readReplies, name="vocalizerWine replies", daemon=True).start()
		threading.Thread(target=self._readErrors, name="vocalizerWine errors", daemon=True).start()

	def _readExactly(self, length: int) -> bytes | None:
		assert self._process.stdout is not None
		data = b""
		while len(data) < length:
			chunk = self._process.stdout.read(length - len(data))
			if not chunk:
				return None
			data += chunk
		return data

	def _readReplies(self) -> None:
		try:
			while True:
				header = self._readExactly(4)
				if header is None:
					break
				(length,) = struct.unpack("<I", header)
				frame = self._readExactly(length)
				if frame is None or length < 5:
					break
				requestId, operation = struct.unpack_from("<IB", frame)
				with self._pendingLock:
					waiting = self._pending.get(requestId)
				if waiting is not None:
					waiting.put((operation, frame[5:]))
		finally:
			self._alive = False
			with self._pendingLock:
				for waiting in self._pending.values():
					waiting.put(None)

	def _readErrors(self) -> None:
		assert self._process.stderr is not None
		for line in self._process.stderr:
			log.debug(f"Vocalizer engine host: {line.decode('utf-8', 'replace').rstrip()}")

	def _send(self, requestId: int, operation: int, body: bytes) -> None:
		assert self._process.stdin is not None
		frame = struct.pack("<IIB", 5 + len(body), requestId, operation) + body
		with self._writeLock:
			try:
				self._process.stdin.write(frame)
				self._process.stdin.flush()
			except OSError as e:
				raise HostError("the Vocalizer engine host is not running") from e

	def call(self, operation: int, body: bytes = b"", onEvent: Any = None) -> tuple[int, bytes]:
		"""Send one request and return the engine's result code and the rest of the answer.

		While the request runs, each event the host sends for it goes to *onEvent*, whose result is
		sent back as the event's answer.
		"""
		if not self._alive:
			raise HostError("the Vocalizer engine host is not running")
		answers: queue.SimpleQueue[tuple[int, bytes] | None] = queue.SimpleQueue()
		with self._pendingLock:
			requestId = self._nextId
			self._nextId += 1
			self._pending[requestId] = answers
		try:
			self._send(requestId, operation, body)
			while True:
				answer = answers.get()
				if answer is None:
					raise HostError("the Vocalizer engine host stopped")
				answerOperation, answerBody = answer
				if answerOperation == OP_EVENT:
					result = NUAN_E_TTS_USERSTOP
					try:
						result = onEvent(answerBody) if onEvent is not None else NUAN_OK
					except Exception:
						log.exception("Vocalizer engine host: handling audio")
					self._send(requestId, OP_EVENT_REPLY, struct.pack("<I", result & 0xFFFFFFFF))
					continue
				if answerOperation != operation | OP_REPLY or len(answerBody) < 4:
					raise HostError(
						f"the Vocalizer engine host answered {answerOperation:#x} to {operation:#x}"
					)
				(code,) = struct.unpack_from("<I", answerBody)
				return code, answerBody[4:]
		finally:
			with self._pendingLock:
				del self._pending[requestId]

	def stop(self) -> None:
		self._alive = False
		try:
			if self._process.stdin is not None:
				self._process.stdin.close()
		except OSError:
			pass
		try:
			self._process.wait(timeout=5)
		except subprocess.TimeoutExpired:
			self._process.kill()
			self._process.wait()


def _counted(data: bytes) -> bytes:
	return struct.pack("<I", len(data)) + data


class _Engine:
	"""The functions of the add-on's ve2 package, done through the host program."""

	def __init__(self, ve2Dir: Path, veTypes: ModuleType, exe: Path) -> None:
		self._dir = ve2Dir
		self._types = veTypes
		self._exe = exe
		self._host: _Host | None = None
		self._lock = threading.Lock()
		self._callbacks: dict[bytes, Any] = {}
		self.hSpeechClass: Any = None

	# Errors

	def _check(self, code: int, name: str) -> None:
		if code not in (NUAN_OK, NUAN_E_TTS_USERSTOP):
			raise self._types.VeError(code, f"Vocalizer Error: {name}: {code:x}")

	def _call(self, operation: int, name: str, body: bytes = b"", onEvent: Any = None) -> bytes:
		host = self._host
		if host is None:
			raise self._types.VeError(HOST_ERROR, f"Vocalizer Error: {name}: the engine is not initialized")
		try:
			code, rest = host.call(operation, body, onEvent)
		except HostError as e:
			raise self._types.VeError(HOST_ERROR, f"Vocalizer Error: {name}: {e}") from e
		self._check(code, name)
		return rest

	def _records(self, data: bytes, recordType: type) -> list[Any]:
		(count,) = struct.unpack_from("<H", data)
		size = ctypes.sizeof(recordType)
		return [recordType.from_buffer_copy(data, 2 + i * size) for i in range(count)]

	# Starting and stopping

	def initialize(self, resourcePaths: list[str]) -> None:
		vt = self._types
		resourcePaths.insert(0, str(self._dir / "common"))
		with self._lock:
			if self._host is None:
				try:
					self._host = _Host(self._exe)
				except (OSError, subprocess.SubprocessError) as e:
					raise vt.VeError(
						HOST_ERROR, f"Vocalizer Error: cannot run the engine in Wine: {e}"
					) from e
		try:
			sizes = self._call(
				OP_LOAD, "LoadLibrary", windowsPath(self._dir / "lib" / "AMD64").encode("utf-8")
			)
			expected = (
				vt.VE_LANGUAGE,
				vt.VE_VOICEINFO,
				vt.VE_SPEECHDBINFO,
				vt.VE_PARAM,
				vt.VE_MARKINFO,
				vt.VE_HSAFE,
			)
			got = struct.unpack_from(f"<{len(expected)}I", sizes)
			if got != tuple(ctypes.sizeof(t) for t in expected):
				raise vt.VeError(
					HOST_ERROR, f"Vocalizer Error: the engine's structures differ in size: {got}"
				)
			body = struct.pack("<H", len(resourcePaths))
			body += b"".join(_counted(windowsPath(path).encode("utf-8")) for path in resourcePaths)
			self._call(OP_INIT, "ve_ttsInitialize", body)
		except BaseException:
			self._stopHost()
			raise
		self.hSpeechClass = vt.VE_HSAFE()

	def _stopHost(self) -> None:
		with self._lock:
			host, self._host = self._host, None
		if host is not None:
			host.stop()
		self._callbacks.clear()
		self.hSpeechClass = None

	def terminate(self) -> None:
		try:
			if self._host is not None and self.hSpeechClass is not None:
				try:
					self._call(OP_TERM, "ve_ttsUnInitialize")
				except self._types.VeError:
					pass
		finally:
			self._stopHost()

	@contextmanager
	def preOpenVocalizer(self, resourcePaths: list[str]) -> Any:
		wasInit = self.hSpeechClass is not None
		success = False
		try:
			if not wasInit:
				self.initialize(resourcePaths)
			success = True
		except self._types.VeError:
			pass
		try:
			yield success
		finally:
			if not wasInit:
				self.terminate()

	# Instances

	def open(self, voice: str | None, callback: Any) -> tuple[Any, str]:
		vt = self._types
		instance = vt.VE_HSAFE.from_buffer_copy(self._call(OP_OPEN, "ve_ttsOpen"))
		if voice is None:
			language = self.getLanguageList()[0].szLanguage
			voice = self.getVoiceList(language)[0].szVoiceName
		self.setParamList(
			instance,
			(vt.VE_PARAM_VOICE, voice),
			(vt.VE_PARAM_MARKER_MODE, vt.VE_MRK_ON),
			(vt.VE_PARAM_INITMODE, vt.VE_INITMODE_LOAD_ONCE_OPEN_ALL),
			(vt.VE_PARAM_TEXTMODE, vt.VE_TEXTMODE_STANDARD),
			(vt.VE_PARAM_TYPE_OF_CHAR, vt.VE_TYPE_OF_CHAR_UTF8),
			(vt.VE_PARAM_READMODE, vt.VE_READMODE_SENT),
			(vt.VE_PARAM_FREQUENCY, 22),
		)
		self._callbacks[bytes(instance)] = callback
		return instance, voice

	def close(self, instance: Any) -> None:
		self._callbacks.pop(bytes(instance), None)
		self._call(OP_CLOSE, "ve_ttsClose", bytes(instance))

	# Speaking

	def processText2Speech(self, instance: Any, text: str) -> None:
		callback = self._callbacks.get(bytes(instance))
		data = text.encode("utf-8", "replace")
		self._call(
			OP_SPEAK,
			"ve_ttsProcessText2Speech",
			bytes(instance) + data,
			lambda body: self._deliver(instance, callback, body),
		)

	def _deliver(self, instance: Any, callback: Any, body: bytes) -> int:
		"""Hand one buffer of audio to the driver's callback, as the engine itself would."""
		vt = self._types
		if callback is None:
			return NUAN_OK
		(pcmLength,) = struct.unpack_from("<I", body)
		pcm = body[4 : 4 + pcmLength]
		(markCount,) = struct.unpack_from("<I", body, 4 + pcmLength)
		markSize = ctypes.sizeof(vt.VE_MARKINFO)
		marksAt = 8 + pcmLength
		outData = vt.VE_OUTDATA()
		message = vt.VE_CALLBACKMSG()
		message.pParam = ctypes.cast(ctypes.pointer(outData), ctypes.c_void_p)
		message.eMessage = VE_MSG_OUTBUFREQ
		result = callback(instance, None, ctypes.pointer(message))
		if result != NUAN_OK:
			return result
		pcmLength = min(pcmLength, outData.cntPcmBufLen) if outData.pOutPcmBuf else 0
		if pcmLength:
			ctypes.memmove(outData.pOutPcmBuf, pcm, pcmLength)
		markRoom = outData.cntMrkListLen // markSize if outData.pMrkList else 0
		markCount = min(markCount, markRoom)
		for i in range(markCount):
			outData.pMrkList[i] = vt.VE_MARKINFO.from_buffer_copy(body, marksAt + i * markSize)
		outData.cntPcmBufLen = pcmLength
		outData.cntMrkListLen = markCount
		message.eMessage = VE_MSG_OUTBUFDONE
		return callback(instance, None, ctypes.pointer(message))

	# Parameters

	def _params(self, idAndValues: Sequence[tuple[int, Any]]) -> Any:
		vt = self._types
		params = (vt.VE_PARAM * len(idAndValues))()
		for i, pair in enumerate(idAndValues):
			params[i].ID = pair[0]
			if isinstance(pair[1], int):
				params[i].uValue.usValue = ctypes.c_ushort(pair[1])
			elif isinstance(pair[1], str):
				params[i].uValue.szStringValue = pair[1].encode("utf-8")
			elif isinstance(pair[1], bytes):
				# A voice name read from the engine's own lists, as open() passes when given no voice.
				params[i].uValue.szStringValue = pair[1]
		return params

	def setParamList(self, instance: Any, *idAndValues: tuple[int, Any]) -> None:
		params = self._params(idAndValues)
		body = bytes(instance) + struct.pack("<H", len(idAndValues)) + bytes(params)
		self._call(OP_SET_PARAMS, "ve_ttsSetParamList", body)

	def getParamList(self, instance: Any, *idAndTypes: tuple[int, type]) -> list[Any]:
		vt = self._types
		params = self._params([(pair[0], None) for pair in idAndTypes])
		body = bytes(instance) + struct.pack("<H", len(idAndTypes)) + bytes(params)
		answer = self._call(OP_GET_PARAMS, "ve_ttsGetParamList", body)
		params = (vt.VE_PARAM * len(idAndTypes)).from_buffer_copy(answer)
		return [
			params[i].uValue.usValue if pair[1] is int else params[i].uValue.szStringValue.decode("utf-8")
			for i, pair in enumerate(idAndTypes)
		]

	# Languages and voices

	def getLanguageList(self) -> list[Any]:
		return self._records(self._call(OP_LANGUAGES, "ve_ttsGetLanguageList"), self._types.VE_LANGUAGE)

	def getVoiceList(self, languageName: bytes | str) -> list[Any]:
		if isinstance(languageName, str):
			languageName = languageName.encode("utf-8")
		answer = self._call(OP_VOICES, "ve_ttsGetVoiceList", languageName)
		return self._records(answer, self._types.VE_VOICEINFO)

	def getSpeechDBList(self, languageName: str, voiceName: str) -> list[str]:
		body = _counted(languageName.encode("utf-8")) + voiceName.encode("utf-8")
		answer = self._call(OP_SPEECH_DBS, "ve_ttsGetSpeechDBList", body)
		return [
			info.szVoiceOperatingPoint.decode("utf-8")
			for info in self._records(answer, self._types.VE_SPEECHDBINFO)
		]

	def resourceLoad(self, contentType: bytes | str, content: bytes, instance: Any) -> Any:
		# The add-on hands ctypes a str, which ctypes passes as a wide string, so that is what the
		# engine is given here too.
		if isinstance(contentType, str):
			contentType = contentType.encode("utf-16-le") + b"\0\0"
		else:
			contentType += b"\0"
		body = bytes(instance) + _counted(contentType) + bytes(content)
		return self._types.VE_HSAFE.from_buffer_copy(self._call(OP_RESOURCE_LOAD, "ve_ttsResourceLoad", body))

	# Product information

	def getAdditionalProductInfo(self) -> Any:
		answer = self._call(OP_ADDITIONAL_INFO, "ve_ttsGetAdditionalProductInfo")
		return self._types.VE_ADDITIONAL_PRODUCTINFO.from_buffer_copy(answer)

	def getProductVersion(self) -> Any:
		answer = self._call(OP_PRODUCT_VERSION, "ve_ttsGetProductVersion")
		return self._types.VE_PRODUCT_VERSION.from_buffer_copy(answer)


#: The add-on module's public functions, which the stand-in takes from its _Engine.
_FUNCTIONS = (
	"initialize",
	"open",
	"close",
	"terminate",
	"processText2Speech",
	"setParamList",
	"getParamList",
	"getLanguageList",
	"getVoiceList",
	"getSpeechDBList",
	"resourceLoad",
	"getAdditionalProductInfo",
	"getProductVersion",
	"preOpenVocalizer",
)


def isVocalizerEngineDir(directory: Path) -> bool:
	"""Whether *directory* is a Vocalizer Expressive 2 ``ve2`` package with its 64-bit libraries."""
	return (directory / "veTypes.py").is_file() and all(
		(directory / "lib" / "AMD64" / name).is_file() for name in ("ve.dll", "vplatform.dll", "msvcr110.dll")
	)


class _Loader(importlib.abc.Loader):
	def __init__(self, directory: Path, exe: Path) -> None:
		self._dir = directory
		self._exe = exe

	def create_module(self, spec: importlib.machinery.ModuleSpec) -> None:
		return None

	def exec_module(self, module: ModuleType) -> None:
		module.__file__ = str(self._dir / "__init__.py")
		veTypes = importlib.import_module(module.__name__ + ".veTypes")
		languages = importlib.import_module(module.__name__ + ".languages")
		for name in dir(veTypes):
			if not name.startswith("_"):
				setattr(module, name, getattr(veTypes, name))
		module.getLocaleNameFromTLW = languages.getLocaleNameFromTLW
		engine = _Engine(self._dir, veTypes, self._exe)
		module._engine = engine
		module.veCheckForError = lambda result, func, args: engine._check(result, func.__name__)
		for name in _FUNCTIONS:
			setattr(module, name, getattr(engine, name))
		log.info(f"Vocalizer Expressive engine in {self._dir} runs through Wine")


class _Finder(importlib.abc.MetaPathFinder):
	"""Finds a driver's ``ve2`` package and gives the stand-in in its place."""

	def __init__(self, exe: Path) -> None:
		self.exe = exe

	def find_spec(
		self,
		fullname: str,
		path: Iterable[str] | None,
		target: ModuleType | None = None,
	) -> importlib.machinery.ModuleSpec | None:
		parts = fullname.split(".")
		if len(parts) != 3 or parts[0] != "synthDrivers" or parts[2] != "ve2" or not path:
			return None
		for entry in path:
			directory = Path(entry) / "ve2"
			if isVocalizerEngineDir(directory):
				spec = importlib.machinery.ModuleSpec(
					fullname,
					_Loader(directory, self.exe),
					origin=str(directory / "__init__.py"),
					is_package=True,
				)
				# veTypes and languages are the add-on's own modules beside the package.
				spec.submodule_search_locations = [str(directory)]
				return spec
			if (directory / "__init__.py").is_file():
				# The package is there, but it is not the engine this module knows.
				return None
		return None


def _dropEngineDrivers(keep: str | None) -> None:
	"""Forget the imported synth drivers whose ve2 package is the engine, but for the module keep, so that
	the next import finds them through the finder as it now stands."""
	for name in [n for n in sys.modules if n.startswith("synthDrivers.") and n.count(".") == 1]:
		if name == keep:
			continue
		module = sys.modules.get(name)
		paths = getattr(module, "__path__", None) or ()
		if not any(isVocalizerEngineDir(Path(entry) / "ve2") for entry in paths):
			continue
		for loaded in [n for n in sys.modules if n == name or n.startswith(name + ".")]:
			del sys.modules[loaded]


_applied: bool | None = None


def apply(enabled: bool, keep: str | None = None) -> None:
	"""Offer the engine through Wine or not, as the setting says: put the finder on the import path or take
	it off, and forget the drivers imported the other way, but for the running synth's module keep."""
	global _applied
	if enabled == _applied:
		return
	if enabled:
		install()
	else:
		uninstall()
	if _applied is not None:
		_dropEngineDrivers(keep)
	_applied = enabled


def uninstall() -> None:
	sys.meta_path[:] = [finder for finder in sys.meta_path if not isinstance(finder, _Finder)]


def install() -> bool:
	"""Put the stand-in finder on the import path, if this installation has the host program.

	Returns whether the finder is installed. It goes first, as the ordinary finder would otherwise load
	the add-on's own package; installing it again does nothing.
	"""
	if any(isinstance(finder, _Finder) for finder in sys.meta_path):
		return True
	exe = findHost()
	if exe is None:
		return False
	sys.meta_path.insert(0, _Finder(exe))
	return True
