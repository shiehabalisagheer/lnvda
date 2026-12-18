"""Linux accessibility backends (AT-SPI and Wine bridge) lifecycle and event pumping."""


def initialize() -> None:
	from linuxPlatform.atspi import handler, status
	from linuxPlatform.wine import arbitrator as wineArbitrator
	from linuxPlatform.wine import manager as wineManager

	# Before registering for events, which newer launchers answer by switching IsEnabled on
	# themselves: what claim finds is then what the desktop had before Linda.
	status.claim()
	import globalVars

	# Secure mode, as at the login screen, writes nothing.
	if not globalVars.appArgs.secure:
		status.keepOnForLaterPrograms()
	handler.initialize()
	wineArbitrator.initialize()
	wineManager.initialize()
	status.reportUnreadable()


def terminate() -> None:
	from linuxPlatform.atspi import handler
	from linuxPlatform.wine import arbitrator as wineArbitrator
	from linuxPlatform.wine import manager as wineManager

	wineManager.terminate()
	wineArbitrator.terminate()
	handler.terminate()


def pumpAll() -> None:
	from linuxPlatform.atspi import handler
	from linuxPlatform.wine import manager as wineManager
	from linuxPlatform.wine import server as wineServer

	wineServer.pumpAll()
	wineManager.pumpAll()
	handler.pumpAll()
