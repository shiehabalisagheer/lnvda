# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 LNVDA contributors
# This file may be used under the terms of the GNU General Public License, version 2 or later, as modified by the NVDA license.
# For full terms and any additional permissions, see the NVDA license file: https://github.com/nvaccess/nvda/blob/master/copying.txt

"""Unit tests for the installation of an updated add-on at the start after the update."""

import os
import tempfile
import unittest
from unittest.mock import PropertyMock, patch

import addonHandler
import NVDAState
from addonStore.models.status import AddonStateCategory


class TestAddonUpdate(unittest.TestCase):
	"""An update leaves the old version's directory, marked for removal, and the new one's, pending installation.
	The new one can take the old one's place only once that has been removed.
	"""

	def setUp(self) -> None:
		tempDir = tempfile.TemporaryDirectory()
		self.addCleanup(tempDir.cleanup)
		self.addonsDir = tempDir.name
		state = addonHandler.AddonsState()
		state[AddonStateCategory.PENDING_REMOVE].add("example")
		state[AddonStateCategory.PENDING_INSTALL].add("example")
		self.state = state
		for patcher in (
			patch.object(addonHandler, "state", state),
			patch.object(addonHandler, "_failedPendingInstalls", set()),
			patch.object(addonHandler, "_failedPendingRemovals", set()),
			patch.object(state, "save"),
			patch.object(NVDAState, "shouldWriteToDisk", return_value=True),
			patch.object(
				type(NVDAState.WritePaths),
				"addonsDir",
				new_callable=PropertyMock,
				return_value=self.addonsDir,
			),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self._makeAddon("example", "1.0")
		self._makeAddon("example" + addonHandler.ADDON_PENDINGINSTALL_SUFFIX, "2.0")

	def _makeAddon(self, directory: str, version: str) -> None:
		path = os.path.join(self.addonsDir, directory)
		os.mkdir(path)
		with open(os.path.join(path, addonHandler.MANIFEST_FILENAME), "w", encoding="utf-8") as f:
			f.write(f"name = example\nsummary = Test\nauthor = Test\nversion = {version}\n")

	def _start(self, reverse: bool) -> None:
		"""Lists the add-ons as the first load does, on a file system that gives their names in this order."""
		names = sorted(os.listdir(self.addonsDir), reverse=reverse)
		listdir = os.listdir
		with patch.object(
			addonHandler.os,
			"listdir",
			lambda path: names if path == self.addonsDir else listdir(path),
		):
			addons = list(addonHandler._getAvailableAddonsFromPath(self.addonsDir, isFirstLoad=True))
		self.assertEqual(
			[(a.path, a.version) for a in addons], [(os.path.join(self.addonsDir, "example"), "2.0")]
		)
		self.assertEqual(os.listdir(self.addonsDir), ["example"])
		self.assertFalse(self.state[AddonStateCategory.PENDING_INSTALL])
		self.assertFalse(self.state[AddonStateCategory.PENDING_REMOVE])

	def test_oldVersionListedFirst(self) -> None:
		"""Windows lists names alphabetically, so the old version comes first."""
		self._start(reverse=False)

	def test_newVersionListedFirst(self) -> None:
		"""A Linux file system lists names in an order of its own, in which the new version can come first."""
		self._start(reverse=True)
