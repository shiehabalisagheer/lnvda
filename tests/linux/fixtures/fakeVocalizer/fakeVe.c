/*
 * A stand-in for Vocalizer Expressive 2's Windows libraries, for test_vocalizerWine.py: built three times,
 * as ve.dll, as vplatform.dll (-DFAKE_VPLATFORM) and as msvcr110.dll (-DFAKE_MSVCR), with the functions
 * linda_ve_host64.exe calls. It has one language and one voice, and starts only when one of its data
 * directories holds a file named fakevoice, as the real engine starts only with a voice installed.
 *
 * Speaking a text, it fills three buffers of audio, byte i of each being (i + buffer) & 0xff, the first
 * as long as the text and the others half as long, each with one bookmark mark whose id is its buffer's
 * number. It stops when the callback returns anything but 0, and returns what the callback returned.
 */
#include <windows.h>
#include <stdint.h>
#include <string.h>

#define EXPORT __declspec(dllexport)

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved);
BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
	(void)instance;
	(void)reason;
	(void)reserved;
	return TRUE;
}

#ifdef FAKE_VPLATFORM
typedef struct {
	uint16_t fmtVersion;
	const char *pBinBrokerInfo;
	void *pIHeap, *hHeap, *pICritSec, *hCSClass, *pIDataStream, *pIDataMapping, *hDataClass, *pILog, *hLog;
} VE_INSTALL;
typedef struct {
	uint16_t fmtVersion, u16NbrOfDataInstall;
	wchar_t **apDataInstall;
} VPLATFORM_RESOURCES;

EXPORT uint32_t vplatform_GetInterfaces(VE_INSTALL *install, VPLATFORM_RESOURCES *resources);
EXPORT uint32_t vplatform_ReleaseInterfaces(VE_INSTALL *install);

uint32_t vplatform_GetInterfaces(VE_INSTALL *install, VPLATFORM_RESOURCES *resources) {
	BOOL voice = FALSE;
	for (uint16_t i = 0; i < resources->u16NbrOfDataInstall; i++) {
		wchar_t path[1024];
		wsprintfW(path, L"%s\\fakevoice", resources->apDataInstall[i]);
		if (GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES) {
			voice = TRUE;
		}
	}
	/* The engine reads what it was given through the install structure; here, whether it has a voice. */
	install->hDataClass = (void *)(intptr_t)(voice ? 1 : 0);
	install->hHeap = (void *)0x4EA9;
	return 0;
}

uint32_t vplatform_ReleaseInterfaces(VE_INSTALL *install) {
	(void)install;
	return 0;
}
#elif !defined(FAKE_MSVCR)
typedef struct {
	void *pHandleData;
	uint32_t u32Check;
} VE_HSAFE;
typedef struct {
	uint16_t fmtVersion;
	const char *pBinBrokerInfo;
	void *pIHeap, *hHeap, *pICritSec, *hCSClass, *pIDataStream, *pIDataMapping, *hDataClass, *pILog, *hLog;
} VE_INSTALL;
typedef struct {
	int eTextFormat;
	size_t cntTextLength;
	const char *szInText;
} VE_INTEXT;
typedef struct {
	uint32_t ID;
	union {
		uint16_t usValue;
		char szStringValue[128];
	} uValue;
} VE_PARAM;
typedef struct {
	uint32_t eMessage;
	int32_t lValue;
	void *pParam;
} VE_CALLBACKMSG;
typedef struct {
	char szLanguage[128], szLanguageTLW[4], szVersion[128];
} VE_LANGUAGE;
typedef struct {
	char szVersion[128], szLanguage[128], szVoiceName[128], szVoiceAge[128], szVoiceType[128];
} VE_VOICEINFO;
typedef struct {
	char szVersion[128], szLanguage[128], szVoiceName[128], szVoiceOperatingPoint[128];
	uint16_t u16Freq;
} VE_SPEECHDBINFO;
typedef struct {
	uint32_t ulMrkInfo, eMrkType;
	size_t cntSrcPos, cntSrcTextLen, cntDestPos, cntDestLen;
	uint16_t usPhoneme;
	uint32_t ulMrkId, ulParam;
	const char *szPromptID;
} VE_MARKINFO;
typedef struct {
	uint32_t eAudioFormat;
	size_t cntPcmBufLen;
	void *pOutPcmBuf;
	size_t cntMrkListLen;
	VE_MARKINFO *pMrkList;
} VE_OUTDATA;
typedef uint32_t (*VE_CBOUTNOTIFY)(VE_HSAFE, void *, VE_CALLBACKMSG *);
typedef struct {
	void *userData;
	VE_CBOUTNOTIFY pfOutNotify;
} VE_OUTDEVINFO;

#define INSTANCES 8
static struct {
	VE_OUTDEVINFO device;
	char voice[128];
	uint16_t rate;
} instances[INSTANCES];
static int opened;

static int slotOf(VE_HSAFE handle) {
	intptr_t slot = (intptr_t)handle.pHandleData - 0x1000;
	return slot >= 0 && slot < opened && handle.u32Check == 0xC0FFEE ? (int)slot : -1;
}

EXPORT uint32_t ve_ttsInitialize(VE_INSTALL *install, VE_HSAFE *speechClass);
EXPORT uint32_t ve_ttsUnInitialize(VE_HSAFE speechClass);
EXPORT uint32_t ve_ttsOpen(VE_HSAFE speechClass, void *heap, void *logger, VE_HSAFE *instance);
EXPORT uint32_t ve_ttsClose(VE_HSAFE instance);
EXPORT uint32_t ve_ttsSetOutDevice(VE_HSAFE instance, VE_OUTDEVINFO *device);
EXPORT uint32_t ve_ttsProcessText2Speech(VE_HSAFE instance, VE_INTEXT *text);
EXPORT uint32_t ve_ttsSetParamList(VE_HSAFE instance, VE_PARAM *params, uint16_t count);
EXPORT uint32_t ve_ttsGetParamList(VE_HSAFE instance, VE_PARAM *params, uint16_t count);
EXPORT uint32_t ve_ttsGetLanguageList(VE_HSAFE speechClass, VE_LANGUAGE *list, uint16_t *count);
EXPORT uint32_t ve_ttsGetVoiceList(VE_HSAFE speechClass, const char *language, VE_VOICEINFO *list, uint16_t *count);
EXPORT uint32_t ve_ttsGetSpeechDBList(
	VE_HSAFE speechClass, const char *language, const char *voice, VE_SPEECHDBINFO *list, uint16_t *count);
EXPORT uint32_t ve_ttsResourceLoad(VE_HSAFE instance, const void *type, size_t length, const void *content, VE_HSAFE *out);
EXPORT uint32_t ve_ttsGetProductVersion(uint8_t *version);
EXPORT uint32_t ve_ttsGetAdditionalProductInfo(void *info);
EXPORT uint32_t ve_ttsStop(VE_HSAFE instance);
EXPORT uint32_t ve_ttsPause(VE_HSAFE instance);
EXPORT uint32_t ve_ttsResume(VE_HSAFE instance);

uint32_t ve_ttsInitialize(VE_INSTALL *install, VE_HSAFE *speechClass) {
	if (install->fmtVersion != 0x0520 || install->hHeap != (void *)0x4EA9) {
		return 0x80000011;
	}
	if (!install->hDataClass) {
		/* What the real engine says with no voice. */
		return 0x80000012;
	}
	speechClass->pHandleData = (void *)0x5C1A55;
	speechClass->u32Check = 0xC1A55;
	return 0;
}

uint32_t ve_ttsUnInitialize(VE_HSAFE speechClass) {
	(void)speechClass;
	return 0;
}

uint32_t ve_ttsOpen(VE_HSAFE speechClass, void *heap, void *logger, VE_HSAFE *instance) {
	(void)logger;
	if (speechClass.u32Check != 0xC1A55 || heap != (void *)0x4EA9 || opened == INSTANCES) {
		return 0x80000011;
	}
	instance->pHandleData = (void *)(intptr_t)(0x1000 + opened);
	instance->u32Check = 0xC0FFEE;
	instances[opened].rate = 100;
	opened++;
	return 0;
}

uint32_t ve_ttsClose(VE_HSAFE instance) {
	return slotOf(instance) < 0 ? 0x80000011 : 0;
}

uint32_t ve_ttsSetOutDevice(VE_HSAFE instance, VE_OUTDEVINFO *device) {
	int slot = slotOf(instance);
	if (slot < 0) {
		return 0x80000011;
	}
	instances[slot].device = *device;
	return 0;
}

uint32_t ve_ttsProcessText2Speech(VE_HSAFE instance, VE_INTEXT *text) {
	int slot = slotOf(instance);
	if (slot < 0 || !instances[slot].device.pfOutNotify) {
		return 0x80000011;
	}
	for (uint32_t buffer = 0; buffer < 3; buffer++) {
		VE_OUTDATA out = {0};
		VE_CALLBACKMSG message = {0x8, 0, &out};
		uint32_t result = instances[slot].device.pfOutNotify(instance, instances[slot].device.userData, &message);
		if (result) {
			return result;
		}
		size_t length = buffer ? text->cntTextLength / 2 : text->cntTextLength;
		if (length > out.cntPcmBufLen) {
			length = out.cntPcmBufLen;
		}
		uint8_t *pcm = out.pOutPcmBuf;
		for (size_t i = 0; i < length; i++) {
			pcm[i] = (uint8_t)((i + buffer) & 0xff);
		}
		out.cntPcmBufLen = length;
		VE_MARKINFO mark = {0};
		mark.eMrkType = 0x0008;
		mark.ulMrkId = buffer + 1;
		mark.cntSrcPos = buffer;
		mark.szPromptID = "not for LNVDA";
		out.pMrkList[0] = mark;
		out.cntMrkListLen = 1;
		message.eMessage = 0x10;
		result = instances[slot].device.pfOutNotify(instance, instances[slot].device.userData, &message);
		if (result) {
			return result;
		}
	}
	return 0;
}

uint32_t ve_ttsSetParamList(VE_HSAFE instance, VE_PARAM *params, uint16_t count) {
	int slot = slotOf(instance);
	if (slot < 0) {
		return 0x80000011;
	}
	for (uint16_t i = 0; i < count; i++) {
		if (params[i].ID == 2) {
			memcpy(instances[slot].voice, params[i].uValue.szStringValue, 128);
		} else if (params[i].ID == 9) {
			instances[slot].rate = params[i].uValue.usValue;
		}
	}
	return 0;
}

uint32_t ve_ttsGetParamList(VE_HSAFE instance, VE_PARAM *params, uint16_t count) {
	int slot = slotOf(instance);
	if (slot < 0) {
		return 0x80000011;
	}
	for (uint16_t i = 0; i < count; i++) {
		if (params[i].ID == 2) {
			memcpy(params[i].uValue.szStringValue, instances[slot].voice, 128);
		} else if (params[i].ID == 9) {
			params[i].uValue.usValue = instances[slot].rate;
		}
	}
	return 0;
}

uint32_t ve_ttsGetLanguageList(VE_HSAFE speechClass, VE_LANGUAGE *list, uint16_t *count) {
	(void)speechClass;
	if (list) {
		memset(list, 0, sizeof *list);
		strcpy(list->szLanguage, "Arabic");
		strcpy(list->szLanguageTLW, "ARW");
		strcpy(list->szVersion, "2.2.0");
	}
	*count = 1;
	return 0;
}

uint32_t ve_ttsGetVoiceList(VE_HSAFE speechClass, const char *language, VE_VOICEINFO *list, uint16_t *count) {
	(void)speechClass;
	if (strcmp(language, "Arabic")) {
		*count = 0;
		return 0x80000014;
	}
	if (list) {
		memset(list, 0, sizeof *list);
		strcpy(list->szLanguage, "Arabic");
		strcpy(list->szVoiceName, "Maged");
		strcpy(list->szVoiceType, "male");
	}
	*count = 1;
	return 0;
}

uint32_t ve_ttsGetSpeechDBList(
	VE_HSAFE speechClass, const char *language, const char *voice, VE_SPEECHDBINFO *list, uint16_t *count) {
	(void)speechClass;
	(void)language;
	(void)voice;
	if (list) {
		memset(list, 0, sizeof *list);
		strcpy(list->szVoiceOperatingPoint, "premium-high");
		list->u16Freq = 22;
	}
	*count = 1;
	return 0;
}

uint32_t ve_ttsResourceLoad(VE_HSAFE instance, const void *type, size_t length, const void *content, VE_HSAFE *out) {
	(void)type;
	if (slotOf(instance) < 0) {
		return 0x80000011;
	}
	/* Gives back the length and the content's first byte, which the test reads. */
	out->pHandleData = (void *)(intptr_t)length;
	out->u32Check = length ? *(const uint8_t *)content : 0;
	return 0;
}

uint32_t ve_ttsGetProductVersion(uint8_t *version) {
	version[0] = 2;
	version[1] = 2;
	version[2] = 0;
	return 0;
}

uint32_t ve_ttsGetAdditionalProductInfo(void *info) {
	memset(info, 0, 260);
	return 0;
}

uint32_t ve_ttsStop(VE_HSAFE instance) {
	(void)instance;
	return 0;
}

uint32_t ve_ttsPause(VE_HSAFE instance) {
	(void)instance;
	return 0;
}

uint32_t ve_ttsResume(VE_HSAFE instance) {
	(void)instance;
	return 0;
}
#endif
