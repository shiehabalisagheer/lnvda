"""The add-on's ve2/languages.py, as far as test_vocalizerWine.py's stand-in engine needs it."""


def getLocaleNameFromTLW(tlw):
	return {"ARW": "ar"}.get(tlw)
