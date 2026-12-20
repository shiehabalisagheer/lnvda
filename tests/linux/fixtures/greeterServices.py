"""Stand-ins for logind and for GNOME's session manager, as the login screen's supervisor sees them.

	python3 greeterServices.py logind ADDRESS SESSIONS
	python3 greeterServices.py manager

logind answers on the bus at ADDRESS. SESSIONS is JSON, a list of sessions, each with id, uid, seat,
class, type and active: ListSessions lists them, and each has an object with its Class, Type and Active.
The manager owns org.gnome.SessionManager on the session bus, and RegisterClient gives each client a
path of its own, as other programs in the session register too.

Each prints "ready" once it owns its name, then carries out one command a line from standard input and
prints "done" once what it sent has left for the bus:

	active ID true|false   that session's Active, with its PropertiesChanged signal (logind)
	signal NAME APP_ID     QueryEndSession, EndSession or Stop to the client APP_ID registered (manager)
	calls                  prints "calls JSON" first: each method asked, in order, with its arguments,
	                       and for a client's method the APP_ID of that client first

Closing standard input ends the stand-in, and with it its name on the bus.
"""

import json
import os
import sys
import threading

from gi.repository import Gio, GLib

LOGIND = "org.freedesktop.login1"
MANAGER = f"{LOGIND}.Manager"
SESSION = f"{LOGIND}.Session"
SESSION_MANAGER = "org.gnome.SessionManager"
CLIENT = f"{SESSION_MANAGER}.ClientPrivate"

LOGIND_XML = f"""
<node>
	<interface name="{MANAGER}">
		<method name="ListSessions"><arg direction="out" type="a(susso)"/></method>
	</interface>
	<interface name="{SESSION}">
		<property name="Class" type="s" access="read"/>
		<property name="Type" type="s" access="read"/>
		<property name="Active" type="b" access="read"/>
	</interface>
</node>
"""
MANAGER_XML = f"""
<node>
	<interface name="{SESSION_MANAGER}">
		<method name="RegisterClient">
			<arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="out" type="o"/>
		</method>
	</interface>
	<interface name="{CLIENT}">
		<method name="EndSessionResponse"><arg direction="in" type="b"/><arg direction="in" type="s"/></method>
		<signal name="QueryEndSession"><arg type="u"/></signal>
		<signal name="EndSession"><arg type="u"/></signal>
		<signal name="Stop"/>
	</interface>
</node>
"""
#: The arguments each signal carries.
SIGNALS = {
	"QueryEndSession": GLib.Variant("(u)", (0,)),
	"EndSession": GLib.Variant("(u)", (0,)),
	"Stop": None,
}

calls: list = []
#: Each client's path, by the APP_ID it registered with.
clients: dict[str, str] = {}


def sessionPath(sessionId: str) -> str:
	return f"/org/freedesktop/login1/session/{sessionId}"


def main() -> None:
	role = sys.argv[1]
	loop = GLib.MainLoop()
	if role == "logind":
		address = sys.argv[2]
		sessions = {session["id"]: session for session in json.loads(sys.argv[3])}
		name = LOGIND
		connection = Gio.DBusConnection.new_for_address_sync(
			address,
			Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
			None,
			None,
		)
		node = Gio.DBusNodeInfo.new_for_xml(LOGIND_XML)

		def onManagerCall(connection, sender, objectPath, interface, method, parameters, invocation):
			calls.append([method])
			listed = [
				(session["id"], session["uid"], "gdm", session["seat"], sessionPath(session["id"]))
				for session in sessions.values()
			]
			invocation.return_value(GLib.Variant("(a(susso))", (listed,)))

		def onGetProperty(connection, sender, objectPath, interface, propertyName):
			session = sessions[objectPath.rsplit("/", 1)[-1]]
			if propertyName == "Active":
				return GLib.Variant("b", session["active"])
			return GLib.Variant("s", session[propertyName.lower()])

		connection.register_object(
			"/org/freedesktop/login1", node.lookup_interface(MANAGER), onManagerCall, None, None
		)
		for sessionId in sessions:
			connection.register_object(
				sessionPath(sessionId), node.lookup_interface(SESSION), None, onGetProperty, None
			)
	else:
		name = SESSION_MANAGER
		connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
		node = Gio.DBusNodeInfo.new_for_xml(MANAGER_XML)

		def onCall(connection, sender, objectPath, interface, method, parameters, invocation):
			if method == "RegisterClient":
				appId, startupId = parameters.unpack()
				calls.append([method, appId, startupId])
				clientPath = f"/org/gnome/SessionManager/Client{len(clients) + 1}"
				clients[appId] = clientPath
				connection.register_object(clientPath, node.lookup_interface(CLIENT), onCall, None, None)
				invocation.return_value(GLib.Variant("(o)", (clientPath,)))
				return
			appId = next(app for app, path in clients.items() if path == objectPath)
			calls.append([method, appId, *parameters.unpack()])
			invocation.return_value(None)

		connection.register_object(
			"/org/gnome/SessionManager", node.lookup_interface(SESSION_MANAGER), onCall, None, None
		)
	reply = connection.call_sync(
		"org.freedesktop.DBus",
		"/org/freedesktop/DBus",
		"org.freedesktop.DBus",
		"RequestName",
		GLib.Variant("(su)", (name, 0x4)),
		GLib.VariantType.new("(u)"),
		0,
		-1,
		None,
	).unpack()
	assert reply == (1,), reply
	threading.Thread(target=loop.run, daemon=True).start()
	print("ready", flush=True)
	for line in sys.stdin:
		command, *argument = line.split()
		if command == "active":
			sessionId, value = argument[0], argument[1] == "true"
			sessions[sessionId]["active"] = value
			connection.emit_signal(
				None,
				sessionPath(sessionId),
				"org.freedesktop.DBus.Properties",
				"PropertiesChanged",
				GLib.Variant("(sa{sv}as)", (SESSION, {"Active": GLib.Variant("b", value)}, [])),
			)
		elif command == "signal":
			connection.emit_signal(None, clients[argument[1]], CLIENT, argument[0], SIGNALS[argument[0]])
		elif command == "calls":
			print(f"calls {json.dumps(calls)}", flush=True)
		connection.flush_sync(None)
		print("done", flush=True)
	os._exit(0)


if __name__ == "__main__":
	main()
