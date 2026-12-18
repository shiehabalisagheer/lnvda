"""Qt Quick scenes that Qt 5 draws off the screen for a QQuickWidget, as KDE's System Settings has.

nix develop . -c tests/linux/rig python3 -m pytest -q tests/linux/test_qtQuickWidget.py

Qt 5 gives a QQuickWidget no children: its scene is a top-level window of its own, never shown, the
widget's size and placed where the widget is in its window. The widget takes the focus as Tab reaches
it, sometimes through a filler or two around it, while the scene's own focus does not move, so the
control focused in the scene is the focus. The scene's controls are put inside the widget, so that
moving between them and the window's widgets changes no window, and the one with the focus is not
called invisible. When the widget takes the focus while its scene's own focus is the focus already, as
Tab moves through the boxes of a page, the widget is the new focus, read as a section.
"""

from pathlib import Path

import harness

HARNESS = """
	from linuxPlatform.atspi import client as atspiClient
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import ROOT_PATH, Node

	BUS = ":1.79"
	application = Node(BUS, ROOT_PATH, None)
	parents = {}
	children = {}
	roles = {}
	states = {}
	boxes = {}


	class Client:
		def parent(self, n):
			return parents.get(n.key)

		def children(self, n, limit=None):
			return list(children.get(n.key, ()))

		def childCount(self, n):
			return len(children.get(n.key, ()))

		def childAt(self, n, index):
			kids = children.get(n.key, ())
			return kids[index] if index < len(kids) else None

		def role(self, n):
			return roles[n.key]

		def name(self, n):
			return ""

		def states(self, n):
			return frozenset(states.get(n.key, ()))

		def toolkit(self, n):
			return "Qt"

		def extents(self, n):
			return boxes.get(n.key)

		def topLevel(self, n):
			current = n
			while parents.get(current.key) is not None and parents[current.key] != application:
				current = parents[current.key]
			return current if parents.get(current.key) == application else None

		def interfaces(self, n):
			return frozenset({"Accessible"})


	atspiClient._client = Client()


	def node(path, parent, role, *nodeStates, box=None):
		made = Node(BUS, path, None)
		parents[made.key] = parent
		children.setdefault(parent.key, []).append(made)
		roles[made.key] = role
		states[made.key] = set(nodeStates)
		if box is not None:
			boxes[made.key] = box
		return made


	window = node("/window", application, "frame", "active", "showing", box=(200, 100, 900, 600))
	body = node("/window/body", window, "filler", "showing", box=(200, 100, 900, 600))
	sidebarHost = node("/window/sidebar", body, "filler", "focusable", "showing", box=(200, 100, 250, 600))
	wrapper = node("/window/wrapper", body, "filler", "focusable", "showing", box=(450, 100, 650, 600))
	inner = node("/window/wrapper/inner", wrapper, "filler", "showing", box=(450, 100, 650, 600))
	pageHost = node("/window/wrapper/inner/host", inner, "filler", "focusable", "showing", box=(450, 100, 650, 600))

	sidebar = node("/sidebar", application, "frame", box=(0, 0, 250, 600))
	sidebarRoot = node("/sidebar/root", sidebar, "filler", box=(0, 0, 250, 600))
	sidebarPage = node("/sidebar/page", sidebarRoot, "page tab", "focusable", "focused")
	categories = node("/sidebar/list", sidebarPage, "list", "focusable", "focused")
	appearance = node("/sidebar/list/0", categories, "list item", "focused")
	search = node("/sidebar/search", sidebarPage, "text", "focusable")

	page = node("/page", application, "frame", box=(250, 0, 650, 600))
	pageRoot = node("/page/root", page, "filler", box=(250, 0, 650, 600))
	themes = node("/page/themes", pageRoot, "list", "focusable", "focused")
	breeze = node("/page/themes/0", themes, "list item", "focusable", "focused")
"""


def test_theWidgetsFocusIsTheSceneFocus(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	states[sidebarHost.key].add("focused")
	sidebarFocus = handler._qtQuickWidgetFocus(sidebarHost)
	states[sidebarHost.key].discard("focused")

	states[wrapper.key].add("focused")
	throughWrappers = handler._qtQuickWidgetFocus(wrapper)
	states[wrapper.key].discard("focused")

	notFocused = handler._qtQuickWidgetFocus(pageHost)

	states[breeze.key].discard("focused")
	states[themes.key].discard("focused")
	states[pageHost.key].add("focused")
	nothingFocusedInScene = handler._qtQuickWidgetFocus(pageHost)

	result = {
		"sidebarFocus": sidebarFocus == appearance,
		"throughWrappers": throughWrappers == breeze,
		"notFocused": notFocused is None,
		"nothingFocusedInScene": nothingFocusedInScene is None,
	}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"sidebarFocus": True,
		"throughWrappers": True,
		"notFocused": True,
		"nothingFocusedInScene": True,
	}, done.value


def test_aScenesControlsAreInItsWidget(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	from controlTypes import Role, State

	result = {
		"sidebarIsScene": handler.isQtQuickScene(sidebar),
		"windowIsScene": handler.isQtQuickScene(window),
		"itemIsScene": handler.isQtQuickScene(appearance),
		"sidebarHost": handler.qtQuickWidgetHost(sidebar) == sidebarHost,
		"pageHost": handler.qtQuickWidgetHost(page) == pageHost,
	}
	from linuxPlatform.atspi import roles as atspiRoles

	result["focusedVisible"] = State.INVISIBLE not in atspiRoles.mapStates(
		frozenset({"focused", "enabled"}), Role.LISTITEM, {}
	)
	result["unfocusedInvisible"] = State.INVISIBLE in atspiRoles.mapStates(
		frozenset({"enabled"}), Role.LISTITEM, {}
	)
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {
		"sidebarIsScene": True,
		"windowIsScene": False,
		"itemIsScene": False,
		"sidebarHost": True,
		"pageHost": True,
		"focusedVisible": True,
		"unfocusedInvisible": True,
	}, done.value


def test_aWidgetTakingTheFocusItsSceneAlreadyHadIsASection(tmp_path: Path) -> None:
	code = (
		HARNESS
		+ """
	import types

	import eventHandler

	states[wrapper.key].add("focused")
	event = ("object:state-changed:focused", wrapper, 1, 0, None)
	eventHandler.lastQueuedFocusObject = types.SimpleNamespace(node=categories)
	moved = handler._focusCandidate(event)
	eventHandler.lastQueuedFocusObject = types.SimpleNamespace(node=breeze)
	stayed = handler._focusCandidate(event)
	result = {
		"moved": moved == breeze,
		"stayed": stayed == wrapper,
		"known": handler.qtQuickSceneOfHost(wrapper) == page,
	}
"""
	)
	done = harness.runChild(tmp_path, code, prepare="config", timeout=120)
	done.assertClean()
	assert done.value == {"moved": True, "stayed": True, "known": True}, done.value
