# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 NV Access Limited, Cary-rowen
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Unit tests for the contentRecog.recogUi module."""

from types import SimpleNamespace  # noqa: I001
import threading
import unittest
from unittest.mock import Mock, patch

from contentRecog import recogUi
import exceptions


class _FakeRefreshableRecogResult:
	def __init__(self, allowAutoRefresh: bool):
		self.recognizer = SimpleNamespace(allowAutoRefresh=allowAutoRefresh)


class TestRecognize(unittest.TestCase):
	def test_callCancelledIsReported(self):
		cancellation = exceptions.CallCancelled()
		recognizer = Mock()
		token = object()
		result = SimpleNamespace(
			result=None,
			imageInfo=object(),
			recognizer=recognizer,
			_captureLock=threading.Lock(),
			_captureToken=token,
		)
		results = []

		# The capture runs on a thread of its own, which _recognize starts; its body is run here.
		with patch.object(recogUi, "_captureImage", side_effect=cancellation):
			recogUi.RefreshableRecogResultNVDAObject._captureAndRecognize(result, token, results.append)

		self.assertEqual(results, [cancellation])
		recognizer.recognize.assert_not_called()


class TestScreenCurtainEnableBlock(unittest.TestCase):
	def test_autoRefreshRecognitionDoesNotBlockScreenCurtainOnLinux(self):
		focusObj = _FakeRefreshableRecogResult(allowAutoRefresh=True)
		self.assertFalse(recogUi._shouldBlockScreenCurtainEnable(focusObj))

	def test_nonAutoRefreshRecognitionDoesNotBlockScreenCurtain(self):
		focusObj = _FakeRefreshableRecogResult(allowAutoRefresh=False)
		self.assertFalse(recogUi._shouldBlockScreenCurtainEnable(focusObj))
