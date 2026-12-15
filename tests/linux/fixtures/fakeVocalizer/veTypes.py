"""The Vocalizer Expressive 2 structures and constants that linuxPlatform/vocalizerWine.py reads, with
the layout the add-on's own ve2/veTypes.py gives them, for test_vocalizerWine.py's stand-in engine."""

from ctypes import (
	CFUNCTYPE,
	POINTER,
	Structure,
	Union,
	c_char,
	c_char_p,
	c_int,
	c_size_t,
	c_uint,
	c_uint8,
	c_uint16,
	c_ushort,
	c_void_p,
)

VE_MAX_STRING_LENGTH = 128
NUAN_OK = 0
NUAN_E_TTS_USERSTOP = 0x80000807
VE_PARAM_VOICE = 2
VE_PARAM_VOICE_OPERATING_POINT = 3
VE_PARAM_FREQUENCY = 4
VE_PARAM_TYPE_OF_CHAR = 7
VE_PARAM_SPEECHRATE = 9
VE_PARAM_READMODE = 12
VE_PARAM_TEXTMODE = 13
VE_PARAM_MARKER_MODE = 19
VE_PARAM_INITMODE = 20
VE_INITMODE_LOAD_ONCE_OPEN_ALL = 0xC
VE_TEXTMODE_STANDARD = 1
VE_READMODE_SENT = 1
VE_MRK_ON = 1
VE_TYPE_OF_CHAR_UTF8 = 2
VE_MSG_ENDPROCESS = 0x00000002
VE_MSG_OUTBUFREQ = 0x00000008
VE_MSG_OUTBUFDONE = 0x00000010
VE_MRK_BOOKMARK = 0x0008


class VE_HSAFE(Structure):
	_fields_ = (("pHandleData", c_void_p), ("u32Check", c_uint))


class VE_PARAM_VALUE(Union):
	_fields_ = (("usValue", c_ushort), ("szStringValue", c_char * VE_MAX_STRING_LENGTH))


class VE_PARAM(Structure):
	_fields_ = (("ID", c_uint), ("uValue", VE_PARAM_VALUE))


class VE_CALLBACKMSG(Structure):
	_fields_ = (("eMessage", c_uint), ("lValue", c_int), ("pParam", c_void_p))


VE_CBOUTNOTIFY = CFUNCTYPE(c_uint, VE_HSAFE, c_void_p, POINTER(VE_CALLBACKMSG))


class VE_LANGUAGE(Structure):
	_fields_ = (
		("szLanguage", c_char * VE_MAX_STRING_LENGTH),
		("szLanguageTLW", c_char * 4),
		("szVersion", c_char * VE_MAX_STRING_LENGTH),
	)


class VE_VOICEINFO(Structure):
	_fields_ = tuple(
		(name, c_char * VE_MAX_STRING_LENGTH)
		for name in ("szVersion", "szLanguage", "szVoiceName", "szVoiceAge", "szVoiceType")
	)


class VE_SPEECHDBINFO(Structure):
	_fields_ = tuple(
		(name, c_char * VE_MAX_STRING_LENGTH)
		for name in ("szVersion", "szLanguage", "szVoiceName", "szVoiceOperatingPoint")
	) + (("u16Freq", c_ushort),)


class VE_MARKINFO(Structure):
	_fields_ = (
		("ulMrkInfo", c_uint),
		("eMrkType", c_uint),
		("cntSrcPos", c_size_t),
		("cntSrcTextLen", c_size_t),
		("cntDestPos", c_size_t),
		("cntDestLen", c_size_t),
		("usPhoneme", c_ushort),
		("ulMrkId", c_uint),
		("ulParam", c_uint),
		("szPromptID", c_char_p),
	)


class VE_OUTDATA(Structure):
	_fields_ = (
		("eAudioFormat", c_uint),
		("cntPcmBufLen", c_size_t),
		("pOutPcmBuf", c_void_p),
		("cntMrkListLen", c_size_t),
		("pMrkList", POINTER(VE_MARKINFO)),
	)


class VE_PRODUCT_VERSION(Structure):
	_fields_ = (("major", c_uint8), ("minor", c_uint8), ("maint", c_uint8))


class VE_ADDITIONAL_PRODUCTINFO(Structure):
	_fields_ = (
		("buildYar", c_uint16),
		("buildMonth", c_uint8),
		("buildDay", c_uint8),
		("buildInfoStr", c_char * 256),
	)


class VeError(RuntimeError):
	def __init__(self, code, msg):
		self.code = code
		super().__init__(msg)
