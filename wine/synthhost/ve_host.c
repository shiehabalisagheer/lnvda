/*
 * linda_ve_host64.exe: runs a Vocalizer Expressive 2 engine (ve.dll and vplatform.dll, the Windows
 * libraries of the add-on's ve2 package) in Wine for LNVDA's linuxPlatform/vocalizerWine.py.
 *
 * Requests come on standard input and answers go on standard output, each as a frame:
 *   u32 length of what follows, u32 request id, u8 operation, body
 * An answer carries the request's id and its operation with OP_REPLY set, and its body starts with the
 * engine's u32 result code. While ve_ttsProcessText2Speech runs, each buffer of audio the engine fills is
 * sent as an OP_EVENT frame for that request, holding
 *   u32 bytes of audio, the audio, u32 count of marks, the marks
 * and the engine waits for the OP_EVENT_REPLY frame whose u32 is what the driver's callback returned.
 *
 * Each request runs on a thread of its own, as the driver's calls come from more than one thread on
 * Windows too, so that a call made while speech runs is not held up behind it.
 */
#include <windows.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define VE_MAX_STRING_LENGTH 128
#define NUAN_OK 0u
#define NUAN_E_TTS_USERSTOP 0x80000807u
#define HOST_ERROR 0xE0000001u
#define VE_MSG_OUTBUFREQ 0x00000008u
#define VE_MSG_OUTBUFDONE 0x00000010u
#define VE_CURRENT_VERSION 0x0520
#define VPLATFORM_CURRENT_VERSION 0x0200
#define PCM_BUFFER_BYTES 8192
#define MARK_BUFFER_COUNT 100

enum {
	OP_LOAD = 1,
	OP_INIT = 2,
	OP_TERM = 3,
	OP_PRODUCT_VERSION = 4,
	OP_ADDITIONAL_INFO = 5,
	OP_LANGUAGES = 6,
	OP_VOICES = 7,
	OP_SPEECH_DBS = 8,
	OP_OPEN = 9,
	OP_CLOSE = 10,
	OP_SET_PARAMS = 11,
	OP_GET_PARAMS = 12,
	OP_RESOURCE_LOAD = 13,
	OP_SPEAK = 14,
	OP_EVENT_REPLY = 15,
	OP_EVENT = 0x40,
	OP_REPLY = 0x80,
};

/* The engine's structures, as the add-on's veTypes.py declares them. */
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
	void *start;
	uint32_t cByte, cFlags;
} VPLATFORM_MEMBLOCK;

typedef struct {
	uint16_t fmtVersion;
	uint16_t u16NbrOfDataInstall;
	wchar_t **apDataInstall;
	VPLATFORM_MEMBLOCK stHeap;
	void *pDatPtr_Table;
	wchar_t *szBinaryBrokerFile, *szFileListFile;
	uint32_t rfu1, rfu2;
} VPLATFORM_RESOURCES;

typedef struct {
	int eTextFormat;
	size_t cntTextLength;
	const void *szInText;
} VE_INTEXT;

typedef struct {
	uint32_t ID;
	union {
		uint16_t usValue;
		char szStringValue[VE_MAX_STRING_LENGTH];
	} uValue;
} VE_PARAM;

typedef struct {
	uint32_t eMessage;
	int32_t lValue;
	void *pParam;
} VE_CALLBACKMSG;

typedef struct {
	char szLanguage[VE_MAX_STRING_LENGTH];
	char szLanguageTLW[4];
	char szVersion[VE_MAX_STRING_LENGTH];
} VE_LANGUAGE;

typedef struct {
	char szVersion[VE_MAX_STRING_LENGTH], szLanguage[VE_MAX_STRING_LENGTH], szVoiceName[VE_MAX_STRING_LENGTH],
		szVoiceAge[VE_MAX_STRING_LENGTH], szVoiceType[VE_MAX_STRING_LENGTH];
} VE_VOICEINFO;

typedef struct {
	char szVersion[VE_MAX_STRING_LENGTH], szLanguage[VE_MAX_STRING_LENGTH], szVoiceName[VE_MAX_STRING_LENGTH],
		szVoiceOperatingPoint[VE_MAX_STRING_LENGTH];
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

typedef struct {
	uint8_t major, minor, maint;
} VE_PRODUCT_VERSION;

typedef struct {
	uint16_t buildYear;
	uint8_t buildMonth, buildDay;
	char buildInfoStr[256];
} VE_ADDITIONAL_PRODUCTINFO;

typedef uint32_t (*VE_CBOUTNOTIFY)(VE_HSAFE, void *, VE_CALLBACKMSG *);

typedef struct {
	void *userData;
	VE_CBOUTNOTIFY pfOutNotify;
} VE_OUTDEVINFO;

typedef uint32_t (*fn_getInterfaces)(VE_INSTALL *, VPLATFORM_RESOURCES *);
typedef uint32_t (*fn_releaseInterfaces)(VE_INSTALL *);
typedef uint32_t (*fn_initialize)(VE_INSTALL *, VE_HSAFE *);
typedef uint32_t (*fn_uninitialize)(VE_HSAFE);
typedef uint32_t (*fn_open)(VE_HSAFE, void *, void *, VE_HSAFE *);
typedef uint32_t (*fn_close)(VE_HSAFE);
typedef uint32_t (*fn_setOutDevice)(VE_HSAFE, VE_OUTDEVINFO *);
typedef uint32_t (*fn_process)(VE_HSAFE, VE_INTEXT *);
typedef uint32_t (*fn_params)(VE_HSAFE, VE_PARAM *, uint16_t);
typedef uint32_t (*fn_languages)(VE_HSAFE, VE_LANGUAGE *, uint16_t *);
typedef uint32_t (*fn_voices)(VE_HSAFE, const char *, VE_VOICEINFO *, uint16_t *);
typedef uint32_t (*fn_speechDbs)(VE_HSAFE, const char *, const char *, VE_SPEECHDBINFO *, uint16_t *);
typedef uint32_t (*fn_resourceLoad)(VE_HSAFE, const void *, size_t, const void *, VE_HSAFE *);
typedef uint32_t (*fn_productVersion)(VE_PRODUCT_VERSION *);
typedef uint32_t (*fn_additionalInfo)(VE_ADDITIONAL_PRODUCTINFO *);

static struct {
	fn_getInterfaces getInterfaces;
	fn_releaseInterfaces releaseInterfaces;
	fn_initialize initialize;
	fn_uninitialize uninitialize;
	fn_open open;
	fn_close close;
	fn_setOutDevice setOutDevice;
	fn_process process;
	fn_params setParams;
	fn_params getParams;
	fn_languages languages;
	fn_voices voices;
	fn_speechDbs speechDbs;
	fn_resourceLoad resourceLoad;
	fn_productVersion productVersion;
	fn_additionalInfo additionalInfo;
} ve;

static VE_INSTALL install;
static VE_HSAFE speechClass;
static BOOL loaded, initialized;
static HANDLE output;
static CRITICAL_SECTION writeLock, stateLock;

/* A request's body, and the request it came with. */
typedef struct {
	uint32_t id;
	uint8_t operation;
	uint32_t length;
	uint8_t *body;
} Request;

/* A buffer of growing bytes, for an answer. */
typedef struct {
	uint8_t *data;
	size_t length, capacity;
} Buffer;

static void append(Buffer *buffer, const void *data, size_t length) {
	if (buffer->length + length > buffer->capacity) {
		size_t capacity = buffer->capacity ? buffer->capacity : 256;
		while (capacity < buffer->length + length) {
			capacity *= 2;
		}
		uint8_t *grown = realloc(buffer->data, capacity);
		if (!grown) {
			abort();
		}
		buffer->data = grown;
		buffer->capacity = capacity;
	}
	memcpy(buffer->data + buffer->length, data, length);
	buffer->length += length;
}

static BOOL writeAll(const void *data, DWORD length) {
	const uint8_t *at = data;
	while (length) {
		DWORD written = 0;
		if (!WriteFile(output, at, length, &written, NULL) || !written) {
			return FALSE;
		}
		at += written;
		length -= written;
	}
	return TRUE;
}

static void sendFrame(uint32_t id, uint8_t operation, const void *body, size_t length) {
	uint32_t header[2] = {(uint32_t)(5 + length), id};
	EnterCriticalSection(&writeLock);
	writeAll(header, sizeof header);
	writeAll(&operation, 1);
	if (length) {
		writeAll(body, (DWORD)length);
	}
	LeaveCriticalSection(&writeLock);
}

static void reply(const Request *request, uint32_t code, const void *rest, size_t length) {
	Buffer answer = {0};
	append(&answer, &code, 4);
	if (length) {
		append(&answer, rest, length);
	}
	sendFrame(request->id, (uint8_t)(request->operation | OP_REPLY), answer.data, answer.length);
	free(answer.data);
}

/* Reading a request's body, which says itself where it runs short. */
typedef struct {
	const uint8_t *at, *end;
	BOOL bad;
} Reader;

static const uint8_t *take(Reader *reader, size_t length) {
	if (reader->bad || (size_t)(reader->end - reader->at) < length) {
		reader->bad = TRUE;
		return NULL;
	}
	const uint8_t *at = reader->at;
	reader->at += length;
	return at;
}

static uint16_t takeU16(Reader *reader) {
	const uint8_t *at = take(reader, 2);
	uint16_t value = 0;
	if (at) {
		memcpy(&value, at, 2);
	}
	return value;
}

static uint32_t takeU32(Reader *reader) {
	const uint8_t *at = take(reader, 4);
	uint32_t value = 0;
	if (at) {
		memcpy(&value, at, 4);
	}
	return value;
}

/* The rest of the body, or counted bytes, as a NUL-terminated string the caller frees. */
static char *takeString(Reader *reader, size_t length) {
	const uint8_t *at = take(reader, length);
	char *text = calloc(length + 1, 1);
	if (at && text) {
		memcpy(text, at, length);
	}
	return text;
}

static char *takeCounted(Reader *reader) {
	return takeString(reader, takeU32(reader));
}

static char *takeRest(Reader *reader) {
	return takeString(reader, (size_t)(reader->end - reader->at));
}

static wchar_t *wide(const char *utf8) {
	int length = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
	wchar_t *text = calloc(length > 0 ? (size_t)length : 1, sizeof(wchar_t));
	if (text && length > 0) {
		MultiByteToWideChar(CP_UTF8, 0, utf8, -1, text, length);
	}
	return text;
}

static VE_HSAFE takeHandle(Reader *reader) {
	VE_HSAFE handle = {0};
	const uint8_t *at = take(reader, sizeof handle);
	if (at) {
		memcpy(&handle, at, sizeof handle);
	}
	return handle;
}

/* Waiting for the answers to the audio events of the speech running for each request. */
#define MAX_WAITING 16
static struct {
	uint32_t id;
	HANDLE answered;
	uint32_t result;
	BOOL used;
} waiting[MAX_WAITING];

/* The speech request each instance is running, for its callback; one at a time per instance. */
#define MAX_INSTANCES 64
static struct {
	void *handleData;
	uint32_t request;
	BOOL used;
	VE_MARKINFO marks[MARK_BUFFER_COUNT];
	uint8_t pcm[PCM_BUFFER_BYTES];
} instances[MAX_INSTANCES];

static int instanceSlot(void *handleData) {
	for (int i = 0; i < MAX_INSTANCES; i++) {
		if (instances[i].used && instances[i].handleData == handleData) {
			return i;
		}
	}
	return -1;
}

static uint32_t awaitEventReply(uint32_t id) {
	int slot = -1;
	EnterCriticalSection(&stateLock);
	for (int i = 0; i < MAX_WAITING; i++) {
		if (waiting[i].used && waiting[i].id == id) {
			slot = i;
			break;
		}
	}
	LeaveCriticalSection(&stateLock);
	if (slot < 0) {
		return NUAN_E_TTS_USERSTOP;
	}
	if (WaitForSingleObject(waiting[slot].answered, INFINITE) != WAIT_OBJECT_0) {
		return NUAN_E_TTS_USERSTOP;
	}
	return waiting[slot].result;
}

static uint32_t outNotify(VE_HSAFE instance, void *userData, VE_CALLBACKMSG *message) {
	(void)instance;
	int slot = (int)(intptr_t)userData;
	if (!message || slot < 0 || slot >= MAX_INSTANCES) {
		return NUAN_OK;
	}
	VE_OUTDATA *out = message->pParam;
	if (message->eMessage == VE_MSG_OUTBUFREQ && out) {
		out->pOutPcmBuf = instances[slot].pcm;
		out->cntPcmBufLen = PCM_BUFFER_BYTES;
		out->pMrkList = instances[slot].marks;
		out->cntMrkListLen = MARK_BUFFER_COUNT * sizeof(VE_MARKINFO);
		return NUAN_OK;
	}
	if (message->eMessage != VE_MSG_OUTBUFDONE || !out) {
		return NUAN_OK;
	}
	uint32_t pcmLength = out->pOutPcmBuf ? (uint32_t)min(out->cntPcmBufLen, PCM_BUFFER_BYTES) : 0;
	uint32_t markCount = out->pMrkList ? (uint32_t)min(out->cntMrkListLen, MARK_BUFFER_COUNT) : 0;
	Buffer event = {0};
	append(&event, &pcmLength, 4);
	append(&event, out->pOutPcmBuf, pcmLength);
	append(&event, &markCount, 4);
	for (uint32_t i = 0; i < markCount; i++) {
		VE_MARKINFO mark = out->pMrkList[i];
		/* A pointer into this process means nothing in LNVDA's. */
		mark.szPromptID = NULL;
		append(&event, &mark, sizeof mark);
	}
	uint32_t id = instances[slot].request;
	sendFrame(id, OP_EVENT, event.data, event.length);
	free(event.data);
	return awaitEventReply(id);
}

static FARPROC need(HMODULE module, const char *name, BOOL *missing) {
	FARPROC function = GetProcAddress(module, name);
	if (!function) {
		*missing = TRUE;
	}
	return function;
}

static void load(const Request *request, Reader *reader) {
	char *directory = takeRest(reader);
	wchar_t *wideDirectory = wide(directory);
	uint32_t code = NUAN_OK;
	EnterCriticalSection(&stateLock);
	if (!loaded) {
		wchar_t path[MAX_PATH * 2];
		SetDllDirectoryW(wideDirectory);
		HMODULE modules[3] = {0};
		const wchar_t *names[3] = {L"msvcr110.dll", L"ve.dll", L"vplatform.dll"};
		for (int i = 0; i < 3 && code == NUAN_OK; i++) {
			wsprintfW(path, L"%s\\%s", wideDirectory, names[i]);
			modules[i] = LoadLibraryW(path);
			if (!modules[i]) {
				code = HOST_ERROR;
			}
		}
		if (code == NUAN_OK) {
			BOOL missing = FALSE;
			HMODULE v = modules[1], p = modules[2];
			ve.getInterfaces = (fn_getInterfaces)(void *)need(p, "vplatform_GetInterfaces", &missing);
			ve.releaseInterfaces = (fn_releaseInterfaces)(void *)need(p, "vplatform_ReleaseInterfaces", &missing);
			ve.initialize = (fn_initialize)(void *)need(v, "ve_ttsInitialize", &missing);
			ve.uninitialize = (fn_uninitialize)(void *)need(v, "ve_ttsUnInitialize", &missing);
			ve.open = (fn_open)(void *)need(v, "ve_ttsOpen", &missing);
			ve.close = (fn_close)(void *)need(v, "ve_ttsClose", &missing);
			ve.setOutDevice = (fn_setOutDevice)(void *)need(v, "ve_ttsSetOutDevice", &missing);
			ve.process = (fn_process)(void *)need(v, "ve_ttsProcessText2Speech", &missing);
			ve.setParams = (fn_params)(void *)need(v, "ve_ttsSetParamList", &missing);
			ve.getParams = (fn_params)(void *)need(v, "ve_ttsGetParamList", &missing);
			ve.languages = (fn_languages)(void *)need(v, "ve_ttsGetLanguageList", &missing);
			ve.voices = (fn_voices)(void *)need(v, "ve_ttsGetVoiceList", &missing);
			ve.speechDbs = (fn_speechDbs)(void *)need(v, "ve_ttsGetSpeechDBList", &missing);
			ve.resourceLoad = (fn_resourceLoad)(void *)need(v, "ve_ttsResourceLoad", &missing);
			ve.productVersion = (fn_productVersion)(void *)need(v, "ve_ttsGetProductVersion", &missing);
			ve.additionalInfo = (fn_additionalInfo)(void *)need(v, "ve_ttsGetAdditionalProductInfo", &missing);
			loaded = !missing;
			if (missing) {
				code = HOST_ERROR;
			}
		}
	}
	LeaveCriticalSection(&stateLock);
	uint32_t sizes[6] = {
		sizeof(VE_LANGUAGE),
		sizeof(VE_VOICEINFO),
		sizeof(VE_SPEECHDBINFO),
		sizeof(VE_PARAM),
		sizeof(VE_MARKINFO),
		sizeof(VE_HSAFE),
	};
	reply(request, code, sizes, sizeof sizes);
	free(directory);
	free(wideDirectory);
}

static void initialize(const Request *request, Reader *reader) {
	uint16_t count = takeU16(reader);
	wchar_t **paths = calloc(count ? count : 1, sizeof(wchar_t *));
	for (uint16_t i = 0; i < count && paths; i++) {
		char *path = takeCounted(reader);
		paths[i] = wide(path);
		free(path);
	}
	if (reader->bad || !loaded || !paths) {
		reply(request, HOST_ERROR, NULL, 0);
		return;
	}
	VPLATFORM_RESOURCES resources = {0};
	resources.fmtVersion = VPLATFORM_CURRENT_VERSION;
	resources.u16NbrOfDataInstall = count;
	/* The engine may keep these; they stay for the life of the process. */
	resources.apDataInstall = paths;
	memset(&install, 0, sizeof install);
	install.fmtVersion = VE_CURRENT_VERSION;
	uint32_t code = ve.getInterfaces(&install, &resources);
	if (code == NUAN_OK) {
		code = ve.initialize(&install, &speechClass);
		if (code == NUAN_OK) {
			initialized = TRUE;
		} else {
			ve.releaseInterfaces(&install);
		}
	}
	reply(request, code, NULL, 0);
}

static void terminate(const Request *request) {
	uint32_t code = NUAN_OK;
	if (initialized) {
		code = ve.uninitialize(speechClass);
		ve.releaseInterfaces(&install);
		initialized = FALSE;
	}
	reply(request, code, NULL, 0);
}

static void languages(const Request *request) {
	uint16_t count = 0;
	uint32_t code = ve.languages(speechClass, NULL, &count);
	VE_LANGUAGE *list = calloc(count ? count : 1, sizeof *list);
	if (code == NUAN_OK && count) {
		code = ve.languages(speechClass, list, &count);
	}
	Buffer answer = {0};
	append(&answer, &count, 2);
	append(&answer, list, count * sizeof *list);
	reply(request, code, answer.data, answer.length);
	free(answer.data);
	free(list);
}

static void voices(const Request *request, Reader *reader) {
	char *language = takeRest(reader);
	uint16_t count = 0;
	uint32_t code = ve.voices(speechClass, language, NULL, &count);
	VE_VOICEINFO *list = calloc(count ? count : 1, sizeof *list);
	if (code == NUAN_OK && count) {
		code = ve.voices(speechClass, language, list, &count);
	}
	Buffer answer = {0};
	append(&answer, &count, 2);
	append(&answer, list, count * sizeof *list);
	reply(request, code, answer.data, answer.length);
	free(answer.data);
	free(list);
	free(language);
}

static void speechDbs(const Request *request, Reader *reader) {
	char *language = takeCounted(reader);
	char *voice = takeRest(reader);
	uint16_t count = 0;
	uint32_t code = ve.speechDbs(speechClass, language, voice, NULL, &count);
	VE_SPEECHDBINFO *list = calloc(count ? count : 1, sizeof *list);
	if (code == NUAN_OK && count) {
		code = ve.speechDbs(speechClass, language, voice, list, &count);
	}
	Buffer answer = {0};
	append(&answer, &count, 2);
	append(&answer, list, count * sizeof *list);
	reply(request, code, answer.data, answer.length);
	free(answer.data);
	free(list);
	free(language);
	free(voice);
}

static void openInstance(const Request *request) {
	VE_HSAFE instance = {0};
	uint32_t code = ve.open(speechClass, install.hHeap, install.hLog, &instance);
	if (code == NUAN_OK) {
		int slot = -1;
		EnterCriticalSection(&stateLock);
		for (int i = 0; i < MAX_INSTANCES; i++) {
			if (!instances[i].used) {
				slot = i;
				instances[i].used = TRUE;
				instances[i].handleData = instance.pHandleData;
				instances[i].request = 0;
				break;
			}
		}
		LeaveCriticalSection(&stateLock);
		if (slot < 0) {
			ve.close(instance);
			code = HOST_ERROR;
		} else {
			VE_OUTDEVINFO device = {(void *)(intptr_t)slot, outNotify};
			code = ve.setOutDevice(instance, &device);
		}
	}
	reply(request, code, &instance, sizeof instance);
}

static void closeInstance(const Request *request, Reader *reader) {
	VE_HSAFE instance = takeHandle(reader);
	uint32_t code = ve.close(instance);
	EnterCriticalSection(&stateLock);
	int slot = instanceSlot(instance.pHandleData);
	if (slot >= 0) {
		instances[slot].used = FALSE;
	}
	LeaveCriticalSection(&stateLock);
	reply(request, code, NULL, 0);
}

static void params(const Request *request, Reader *reader, BOOL set) {
	VE_HSAFE instance = takeHandle(reader);
	uint16_t count = takeU16(reader);
	const uint8_t *at = take(reader, (size_t)count * sizeof(VE_PARAM));
	if (!at) {
		reply(request, HOST_ERROR, NULL, 0);
		return;
	}
	VE_PARAM *list = calloc(count ? count : 1, sizeof *list);
	memcpy(list, at, (size_t)count * sizeof *list);
	uint32_t code = set ? ve.setParams(instance, list, count) : ve.getParams(instance, list, count);
	reply(request, code, set ? NULL : list, set ? 0 : (size_t)count * sizeof *list);
	free(list);
}

static void resourceLoad(const Request *request, Reader *reader) {
	VE_HSAFE instance = takeHandle(reader);
	uint32_t typeLength = takeU32(reader);
	const uint8_t *type = take(reader, typeLength);
	size_t contentLength = (size_t)(reader->end - reader->at);
	const uint8_t *content = take(reader, contentLength);
	if (!type || !content) {
		reply(request, HOST_ERROR, NULL, 0);
		return;
	}
	/* The engine may keep the type and the content; they stay for the life of the process. */
	void *keptType = malloc(typeLength ? typeLength : 1);
	void *keptContent = malloc(contentLength ? contentLength : 1);
	memcpy(keptType, type, typeLength);
	memcpy(keptContent, content, contentLength);
	VE_HSAFE loadedResource = {0};
	uint32_t code = ve.resourceLoad(instance, keptType, contentLength, keptContent, &loadedResource);
	reply(request, code, &loadedResource, sizeof loadedResource);
}

static void speak(const Request *request, Reader *reader) {
	VE_HSAFE instance = takeHandle(reader);
	char *text = takeRest(reader);
	EnterCriticalSection(&stateLock);
	int slot = instanceSlot(instance.pHandleData);
	int waitSlot = -1;
	for (int i = 0; slot >= 0 && i < MAX_WAITING; i++) {
		if (!waiting[i].used) {
			waitSlot = i;
			waiting[i].used = TRUE;
			waiting[i].id = request->id;
			ResetEvent(waiting[i].answered);
			break;
		}
	}
	if (slot >= 0) {
		instances[slot].request = request->id;
	}
	LeaveCriticalSection(&stateLock);
	uint32_t code = HOST_ERROR;
	if (slot >= 0 && waitSlot >= 0) {
		VE_INTEXT input = {0, strlen(text), text};
		code = ve.process(instance, &input);
	}
	EnterCriticalSection(&stateLock);
	if (waitSlot >= 0) {
		waiting[waitSlot].used = FALSE;
	}
	LeaveCriticalSection(&stateLock);
	reply(request, code, NULL, 0);
	free(text);
}

static void eventReply(const Request *request, Reader *reader) {
	uint32_t result = takeU32(reader);
	EnterCriticalSection(&stateLock);
	for (int i = 0; i < MAX_WAITING; i++) {
		if (waiting[i].used && waiting[i].id == request->id) {
			waiting[i].result = result;
			SetEvent(waiting[i].answered);
			break;
		}
	}
	LeaveCriticalSection(&stateLock);
}

static DWORD WINAPI handle(void *argument) {
	Request *request = argument;
	Reader reader = {request->body, request->body + request->length, FALSE};
	if (request->operation != OP_LOAD && !loaded) {
		reply(request, HOST_ERROR, NULL, 0);
	} else {
		switch (request->operation) {
		case OP_LOAD:
			load(request, &reader);
			break;
		case OP_INIT:
			initialize(request, &reader);
			break;
		case OP_TERM:
			terminate(request);
			break;
		case OP_PRODUCT_VERSION: {
			VE_PRODUCT_VERSION version = {0};
			uint32_t code = ve.productVersion(&version);
			reply(request, code, &version, sizeof version);
			break;
		}
		case OP_ADDITIONAL_INFO: {
			VE_ADDITIONAL_PRODUCTINFO info = {0};
			uint32_t code = ve.additionalInfo(&info);
			reply(request, code, &info, sizeof info);
			break;
		}
		case OP_LANGUAGES:
			languages(request);
			break;
		case OP_VOICES:
			voices(request, &reader);
			break;
		case OP_SPEECH_DBS:
			speechDbs(request, &reader);
			break;
		case OP_OPEN:
			openInstance(request);
			break;
		case OP_CLOSE:
			closeInstance(request, &reader);
			break;
		case OP_SET_PARAMS:
			params(request, &reader, TRUE);
			break;
		case OP_GET_PARAMS:
			params(request, &reader, FALSE);
			break;
		case OP_RESOURCE_LOAD:
			resourceLoad(request, &reader);
			break;
		case OP_SPEAK:
			speak(request, &reader);
			break;
		default:
			reply(request, HOST_ERROR, NULL, 0);
			break;
		}
	}
	free(request->body);
	free(request);
	return 0;
}

static BOOL readAll(HANDLE input, void *data, DWORD length) {
	uint8_t *at = data;
	while (length) {
		DWORD got = 0;
		if (!ReadFile(input, at, length, &got, NULL) || !got) {
			return FALSE;
		}
		at += got;
		length -= got;
	}
	return TRUE;
}

int wmain(void);

int wmain(void) {
	HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
	output = GetStdHandle(STD_OUTPUT_HANDLE);
	InitializeCriticalSection(&writeLock);
	InitializeCriticalSection(&stateLock);
	for (int i = 0; i < MAX_WAITING; i++) {
		waiting[i].answered = CreateEventW(NULL, FALSE, FALSE, NULL);
	}
	for (;;) {
		uint32_t length = 0;
		if (!readAll(input, &length, 4) || length < 5 || length > 64u * 1024u * 1024u) {
			break;
		}
		uint8_t *frame = malloc(length);
		if (!frame || !readAll(input, frame, length)) {
			free(frame);
			break;
		}
		Request *request = calloc(1, sizeof *request);
		memcpy(&request->id, frame, 4);
		request->operation = frame[4];
		request->length = length - 5;
		request->body = malloc(request->length ? request->length : 1);
		memcpy(request->body, frame + 5, request->length);
		free(frame);
		if (request->operation == OP_EVENT_REPLY) {
			Reader reader = {request->body, request->body + request->length, FALSE};
			eventReply(request, &reader);
			free(request->body);
			free(request);
			continue;
		}
		HANDLE thread = CreateThread(NULL, 0, handle, request, 0, NULL);
		if (thread) {
			CloseHandle(thread);
		} else {
			handle(request);
		}
	}
	/* LNVDA closed the pipe: stop any speech that waits for it, and leave. */
	EnterCriticalSection(&stateLock);
	for (int i = 0; i < MAX_WAITING; i++) {
		if (waiting[i].used) {
			waiting[i].result = NUAN_E_TTS_USERSTOP;
			SetEvent(waiting[i].answered);
		}
	}
	LeaveCriticalSection(&stateLock);
	if (initialized) {
		ve.uninitialize(speechClass);
	}
	ExitProcess(0);
}
