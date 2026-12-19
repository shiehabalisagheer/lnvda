"""Linda's own tests of the Wine bridge handshake, from LNVDA's side: programs that try to pass for a bridge.

The token in the bridge descriptor never crosses the socket: each side proves that it holds it, over
nonces that the other side chose. tests/linux/test_wine_ipc.py runs the bridge's own side, in C under
Wine, against a server that tries to pass for LNVDA.
"""

import json
import os
import secrets
import socket
import tempfile
import threading
import time
import unittest

from linuxPlatform.wine import protocol
from linuxPlatform.wine import server as wineServer

HELLO = {
	"prefixId": "unit",
	"arch": "x64",
	"winePid": 4242,
	"exeName": "notepad.exe",
	"desktopNamespace": "1.Default",
}
#: Seconds the tests wait for the server to take a connection as a session, or to refuse it.
SETTLE = 2.0


class TestWineBridgeHandshake(unittest.TestCase):
	def setUp(self) -> None:
		self._dir = tempfile.TemporaryDirectory()
		os.chmod(self._dir.name, 0o700)
		self.infoPath = os.path.join(self._dir.name, "wine-bridge.json")
		self.server = wineServer.WineBridgeServer(infoPath=self.infoPath, authTimeout=3.0)
		self.server.start()
		with open(self.infoPath, encoding="utf-8") as f:
			self.info = json.load(f)

	def tearDown(self) -> None:
		self.server.stop()
		self._dir.cleanup()

	def _connect(self) -> socket.socket:
		sock = socket.create_connection(("127.0.0.1", self.info["port"]), timeout=SETTLE + 3)
		self.addCleanup(sock.close)
		return sock

	def _sessionsAfterSettling(self, expected: int) -> int:
		deadline = time.monotonic() + SETTLE
		while len(self.server.getSessions()) != expected and time.monotonic() < deadline:
			time.sleep(0.02)
		return len(self.server.getSessions())

	def _hello(self, sock: socket.socket, **extra) -> tuple[str, dict]:
		nonce = secrets.token_hex(32)
		frame = {
			**HELLO,
			"type": "hello",
			"id": 1,
			"protocolVersion": protocol.PROTOCOL_VERSION,
			"nonce": nonce,
		}
		frame.update(extra)
		sock.sendall(protocol.encodeFrame(frame))
		return nonce, protocol.readFrame(sock)

	def _assertRefused(self, reply: dict | None, code: int) -> None:
		self.assertIsNotNone(reply)
		self.assertEqual(reply.get("type"), "response")
		self.assertIs(reply.get("ok"), False)
		self.assertEqual(reply["error"]["code"], code)
		self.assertEqual(self._sessionsAfterSettling(0), 0)

	def test_aBridgeHoldingTheTokenIsTakenAsASession(self):
		sock = self._connect()
		ack = protocol.bridgeHandshake(sock, self.info["token"], HELLO)
		self.assertIs(ack.get("ok"), True, ack)
		self.assertEqual(self._sessionsAfterSettling(1), 1)

	def test_theServerProvesItselfWithoutSendingTheToken(self):
		sock = self._connect()
		bridgeNonce, challenge = self._hello(sock)
		self.assertEqual(challenge.get("type"), "challenge")
		self.assertNotIn(self.info["token"], json.dumps(challenge))
		self.assertTrue(protocol.isHandshakeHex(challenge["nonce"]))
		self.assertNotEqual(challenge["nonce"], bridgeNonce)
		self.assertEqual(
			challenge["proof"],
			protocol.handshakeProof(self.info["token"], "server", bridgeNonce, challenge["nonce"]),
		)

	def test_aWrongProofIsRefused(self):
		sock = self._connect()
		self._hello(sock)
		sock.sendall(protocol.encodeFrame({"type": "auth", "id": 1, "proof": secrets.token_hex(32)}))
		self._assertRefused(protocol.readFrame(sock), protocol.ERR_AUTH_FAILED)

	def test_aProofMadeWithAnotherTokenIsRefused(self):
		sock = self._connect()
		bridgeNonce, challenge = self._hello(sock)
		forged = protocol.handshakeProof("0" * 64, "bridge", challenge["nonce"], bridgeNonce)
		sock.sendall(protocol.encodeFrame({"type": "auth", "id": 1, "proof": forged}))
		self._assertRefused(protocol.readFrame(sock), protocol.ERR_AUTH_FAILED)

	def test_aProofSeenOnceCannotBeReplayed(self):
		# A program that saw a real bridge's whole handshake, nonces and proof, sends it again.
		first = self._connect()
		bridgeNonce, challenge = self._hello(first)
		seenProof = protocol.handshakeProof(self.info["token"], "bridge", challenge["nonce"], bridgeNonce)
		first.sendall(protocol.encodeFrame({"type": "auth", "id": 1, "proof": seenProof}))
		self.assertIs(protocol.readFrame(first).get("ok"), True)
		self.assertEqual(self._sessionsAfterSettling(1), 1)

		replay = self._connect()
		_nonce, newChallenge = self._hello(replay, nonce=bridgeNonce)
		self.assertNotEqual(newChallenge["nonce"], challenge["nonce"])
		replay.sendall(protocol.encodeFrame({"type": "auth", "id": 1, "proof": seenProof}))
		reply = protocol.readFrame(replay)
		self.assertIs(reply.get("ok"), False)
		self.assertEqual(reply["error"]["code"], protocol.ERR_AUTH_FAILED)
		self.assertEqual(self._sessionsAfterSettling(1), 1)

	def test_aRequestInPlaceOfTheProofIsRefused(self):
		sock = self._connect()
		self._hello(sock)
		sock.sendall(protocol.encodeFrame(protocol.makeRequest(1, "a11y.doAction", {"objectId": "x"})))
		self.assertIsNone(protocol.readFrame(sock))
		self.assertEqual(self._sessionsAfterSettling(0), 0)

	def test_aBridgeOfTheOldProtocolIsRefusedBeforeAnyChallenge(self):
		sock = self._connect()
		old = {**HELLO, "type": "hello", "id": 1, "protocolVersion": 1, "token": self.info["token"]}
		sock.sendall(protocol.encodeFrame(old))
		self._assertRefused(protocol.readFrame(sock), protocol.ERR_BAD_VERSION)

	def test_aHelloCarryingTheTokenIsRefused(self):
		sock = self._connect()
		_nonce, reply = self._hello(sock, token=self.info["token"])
		self._assertRefused(reply, protocol.ERR_INVALID_PARAMS)

	def test_aHelloWithoutANonceIsRefused(self):
		for nonce in (None, "", "abc", "G" * 64, secrets.token_hex(32).upper(), 7):
			with self.subTest(nonce=nonce):
				sock = self._connect()
				_n, reply = self._hello(sock, nonce=nonce)
				self._assertRefused(reply, protocol.ERR_INVALID_PARAMS)

	def test_theBridgeSideRefusesAServerThatCannotProveItself(self):
		# protocol.bridgeHandshake, like linda_ipc.c, refuses a challenge whose proof is not the token's,
		# and sends nothing more.
		self.extraFrame = "not read"
		listener = socket.create_server(("127.0.0.1", 0))
		self.addCleanup(listener.close)

		def impostor() -> None:
			conn, _addr = listener.accept()
			with conn:
				protocol.readFrame(conn)
				conn.sendall(
					protocol.encodeFrame(
						protocol.makeChallenge(1, secrets.token_hex(32), secrets.token_hex(32))
					)
				)
				conn.settimeout(1.0)
				try:
					self.extraFrame = protocol.readFrame(conn)
				except (OSError, protocol.ProtocolError):
					self.extraFrame = None

		thread = threading.Thread(target=impostor, daemon=True)
		thread.start()
		sock = socket.create_connection(listener.getsockname(), timeout=3.0)
		with sock, self.assertRaises(protocol.ProtocolError):
			protocol.bridgeHandshake(sock, self.info["token"], HELLO)
		thread.join(3.0)
		self.assertIsNone(self.extraFrame)


if __name__ == "__main__":
	unittest.main()
