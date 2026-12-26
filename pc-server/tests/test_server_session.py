import queue
import socket
import time
import unittest
from unittest import mock

from helpers import FakeBackend, FakeSystem, make_dispatcher
from btremote import protocol
from btremote.actions import Dispatcher
from btremote.auth import AuthManager
from btremote.config import Config
from btremote.server import RfcommServer, Session, ServerEvent, open_rfcomm_listener

ADDR = "AA:BB:CC:DD:EE:01"
OTHER_ADDR = "AA:BB:CC:DD:EE:02"


def wait_until(predicate, timeout=2.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class Peer:
    """Phone side of a socketpair: sends commands and reads server replies."""

    def __init__(self, sock):
        self.sock = sock
        self.reader = protocol.FrameReader(sock.recv)

    def send(self, obj):
        self.sock.sendall(protocol.encode_json(obj))

    def send_raw(self, data):
        self.sock.sendall(data)

    def recv(self, timeout=2.0):
        self.sock.settimeout(timeout)
        frame = self.reader.read_frame()
        if frame is None:
            return None
        frame_type, payload = frame
        if frame_type == protocol.FRAME_JSON:
            return protocol.decode_json(payload)
        meta, jpeg = protocol.parse_image_payload(payload)
        return {"type": "image", "meta": meta, "jpeg": jpeg}

    def expect_eof(self, timeout=2.0):
        self.sock.settimeout(timeout)
        while True:
            try:
                chunk = self.sock.recv(1024)
            except socket.timeout:
                raise AssertionError("expected the server to close the connection")
            if chunk == b"":
                return True

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class ScreenStub:
    def __init__(self):
        self.requests = []

    def capture(self, width=None, quality=None, seq=0):
        self.requests.append((width, quality, seq))
        meta = {"t": "SCREEN", "ok": True, "seq": seq, "w": 640, "h": 360, "quality": quality or 55, "bytes": 6}
        return meta, b"\xff\xd8\x01\x02\xff\xd9"

    def close(self):
        pass


class SessionHarness(unittest.TestCase):
    def open_session(self, config=None, approve=None, address=ADDR, screen=None, confirm_timeout=30.0):
        config = config if config is not None else Config()
        server_sock, client_sock = socket.socketpair()
        backend = FakeBackend()
        system = FakeSystem()
        dispatcher, _, _ = make_dispatcher(screen=screen or ScreenStub(), backend=backend, system=system)
        auth = AuthManager(config, approve=approve)
        events = []
        session = Session(
            server_sock,
            address,
            dispatcher,
            auth,
            on_event=events.append,
            confirm_timeout=confirm_timeout,
            poll_interval=0.05,
        )
        session.start()
        peer = Peer(client_sock)
        self.addCleanup(peer.close)
        self.addCleanup(lambda: session.join(2.0))
        return session, peer, events, backend, system, config

    def hello(self, peer, **extra):
        msg = {"t": "HELLO", "v": protocol.PROTOCOL_VERSION, "device": "Test Phone"}
        msg.update(extra)
        peer.send(msg)


class SessionAuthFlowTests(SessionHarness):
    def test_allowed_device_talks_and_bye_closes(self):
        config = Config()
        config.add_allowed_device(ADDR, "Test Phone")
        session, peer, events, backend, system, _ = self.open_session(config=config)
        self.hello(peer)
        reply = peer.recv()
        self.assertEqual(reply["t"], "AUTH_OK")
        self.assertEqual(reply["v"], protocol.PROTOCOL_VERSION)
        self.assertEqual(reply["via"], "allowed")
        self.assertEqual(reply["server"], "BT Remote")

        peer.send({"t": "MOUSE_CLICK", "button": "left"})
        peer.send({"t": "PING"})
        self.assertEqual(peer.recv()["t"], "PONG")
        self.assertEqual(backend.calls, [("click", "left")])

        peer.send({"t": "BYE"})
        self.assertEqual(peer.recv(), {"t": "RESULT", "for": "BYE", "ok": True})
        peer.expect_eof()
        session.join(2.0)
        self.assertFalse(session.is_alive())
        kinds = [e.kind for e in events]
        self.assertIn("connected", kinds)
        self.assertIn("authenticated", kinds)
        self.assertEqual(kinds[-1], "disconnected")

    def test_unknown_device_gets_pending_then_ok(self):
        config = Config()
        asked = []
        session, peer, events, *_ = self.open_session(config=config, approve=lambda a, n: asked.append((a, n)) or True)
        self.hello(peer)
        first = peer.recv()
        self.assertEqual(first["t"], "AUTH_PENDING")
        second = peer.recv()
        self.assertEqual(second["t"], "AUTH_OK")
        self.assertEqual(second["via"], "approval")
        self.assertEqual(asked, [(ADDR, "Test Phone")])
        self.assertTrue(config.is_allowed(ADDR))
        self.assertIn("pending", [e.kind for e in events])

    def test_unknown_device_denied_closes(self):
        config = Config()
        session, peer, events, *_ = self.open_session(config=config, approve=lambda a, n: False)
        self.hello(peer)
        self.assertEqual(peer.recv()["t"], "AUTH_PENDING")
        denied = peer.recv()
        self.assertEqual(denied["t"], "AUTH_DENIED")
        self.assertEqual(denied["reason"], "APPROVAL_DENIED")
        peer.expect_eof()
        session.join(2.0)
        self.assertIn("denied", [e.kind for e in events])

    def test_pin_required_flow(self):
        config = Config()
        config.set("pair_pin", "135790")
        session, peer, events, *_ = self.open_session(config=config, approve=None)
        self.hello(peer, pin="000000")
        denied = peer.recv()
        self.assertEqual(denied["t"], "AUTH_DENIED")
        self.assertEqual(denied["reason"], "PIN_MISMATCH")

        session2, peer2, events2, *_ = self.open_session(config=config, approve=None)
        self.hello(peer2, pin="135790")
        ok = peer2.recv()
        self.assertEqual(ok["t"], "AUTH_OK")
        self.assertEqual(ok["via"], "pin")

    def test_wrong_version_denied(self):
        session, peer, events, *_ = self.open_session(config=Config(), approve=lambda a, n: True)
        peer.send({"t": "HELLO", "v": 99, "device": "Old App"})
        denied = peer.recv()
        self.assertEqual(denied["reason"], "VERSION_UNSUPPORTED")
        peer.expect_eof()

    def test_command_before_auth_is_rejected_and_repeated_violations_close(self):
        session, peer, events, backend, *_ = self.open_session(config=Config(), approve=None)
        for _ in range(3):
            peer.send({"t": "MOUSE_CLICK", "button": "left"})
        codes = [peer.recv()["code"] for _ in range(3)]
        self.assertEqual(codes, ["NOT_AUTHENTICATED"] * 3)
        peer.expect_eof()
        session.join(2.0)
        self.assertFalse(session.is_alive())
        self.assertEqual(backend.calls, [])
        disconnect = [e for e in events if e.kind == "disconnected"][-1]
        self.assertIn("반복", disconnect.message)

    def test_second_hello_rejected(self):
        config = Config()
        config.add_allowed_device(ADDR, "Test Phone")
        session, peer, events, *_ = self.open_session(config=config)
        self.hello(peer)
        peer.recv()
        self.hello(peer)
        self.assertEqual(peer.recv()["code"], "ALREADY_AUTHENTICATED")

    def test_client_image_frame_rejected(self):
        config = Config()
        config.add_allowed_device(ADDR, "Test Phone")
        session, peer, events, *_ = self.open_session(config=config)
        self.hello(peer)
        peer.recv()
        peer.send_raw(protocol.encode_image_frame({"t": "SCREEN"}, b"\xff\xd8\xff\xd9"))
        self.assertEqual(peer.recv()["code"], "UNEXPECTED_FRAME")
        peer.send({"t": "PING"})
        self.assertEqual(peer.recv()["t"], "PONG")


class SessionProtocolTests(SessionHarness):
    def authed_session(self, **kwargs):
        config = Config()
        config.add_allowed_device(ADDR, "Test Phone")
        session, peer, events, backend, system, _ = self.open_session(config=config, **kwargs)
        self.hello(peer)
        self.assertEqual(peer.recv()["t"], "AUTH_OK")
        return session, peer, events, backend, system

    def test_broken_json_returns_error(self):
        session, peer, events, *_ = self.authed_session()
        peer.send_raw(protocol.encode_frame(protocol.FRAME_JSON, b"{not json"))
        error = peer.recv()
        self.assertEqual(error["t"], "ERROR")
        self.assertEqual(error["code"], "BAD_JSON")

    def test_bad_magic_closes_connection(self):
        session, peer, events, *_ = self.authed_session()
        peer.send_raw(b"XXJ\x00\x00\x00\x02{}")
        peer.expect_eof()
        session.join(2.0)
        disconnect = [e for e in events if e.kind == "disconnected"][-1]
        self.assertIn("프로토콜 오류", disconnect.message)

    def test_command_error_does_not_close_connection(self):
        session, peer, events, backend, *_ = self.authed_session()
        peer.send({"t": "MOUSE_SCROLL", "amount": 999})
        self.assertEqual(peer.recv()["code"], "OUT_OF_RANGE")
        peer.send({"t": "MOUSE_SCROLL", "amount": 1})
        peer.send({"t": "PING"})
        self.assertEqual(peer.recv()["t"], "PONG")
        self.assertEqual(backend.calls, [("scroll", 1)])

    def test_power_guard_over_the_wire(self):
        session, peer, events, backend, system = self.authed_session()
        peer.send({"t": "POWER_REQ", "action": "shutdown"})
        challenge = peer.recv()
        self.assertEqual(challenge["t"], "POWER_CHALLENGE")
        self.assertEqual(challenge["action"], "shutdown")
        self.assertEqual(system.calls, [])

        # Without confirm flag -> error, nothing executed.
        peer.send({"t": "POWER", "action": "shutdown", "nonce": challenge["nonce"]})
        self.assertEqual(peer.recv()["code"], "CONFIRM_REQUIRED")
        self.assertEqual(system.calls, [])

        peer.send({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": challenge["nonce"]})
        result = peer.recv()
        self.assertEqual(result, {"t": "RESULT", "for": "POWER", "ok": True, "action": "shutdown"})
        self.assertEqual(system.calls, [("power", "shutdown")])

        # Replay rejected.
        peer.send({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": challenge["nonce"]})
        self.assertEqual(peer.recv()["code"], "CHALLENGE_INVALID")
        self.assertEqual(system.calls, [("power", "shutdown")])
        self.assertIn("command", [e.kind for e in events])

    def test_screen_image_frame_then_more_commands(self):
        screen = ScreenStub()
        session, peer, events, backend, system = self.authed_session(screen=screen)
        peer.send({"t": "SCREEN", "seq": 42, "width": 640, "quality": 40})
        reply = peer.recv()
        self.assertEqual(reply["type"], "image")
        self.assertEqual(reply["meta"]["t"], "SCREEN")
        self.assertEqual(reply["meta"]["seq"], 42)
        self.assertEqual(reply["meta"]["quality"], 40)
        self.assertEqual(reply["jpeg"], b"\xff\xd8\x01\x02\xff\xd9")
        self.assertEqual(screen.requests, [(640, 40, 42)])
        peer.send({"t": "PING"})
        self.assertEqual(peer.recv()["t"], "PONG")

    def test_text_and_key_flow(self):
        session, peer, events, backend, system = self.authed_session()
        peer.send({"t": "TEXT", "text": "안녕 PC"})
        peer.send({"t": "KEY", "keys": ["ALT", "TAB"]})
        peer.send({"t": "VOLUME", "action": "up"})
        peer.send({"t": "PING"})
        peer.recv()
        self.assertEqual(
            backend.calls,
            [("type_text", "안녕 PC"), ("press_keys", ["ALT", "TAB"])],
        )
        self.assertEqual(system.calls, [("volume", "up")])

    def test_stop_event_ends_session(self):
        session, peer, events, *_ = self.authed_session()
        session.stop_event.set()
        session.join(2.0)
        self.assertFalse(session.is_alive())
        reason = [e for e in events if e.kind == "disconnected"][-1].message
        self.assertEqual(reason, "서버가 중지되었습니다")


class FakeListener:
    def __init__(self, channel):
        self.channel = channel
        self.timeout = None
        self.closed = False
        self._queue = queue.Queue()

    def push(self, conn, addr):
        self._queue.put((conn, addr))

    def settimeout(self, timeout):
        self.timeout = timeout

    def accept(self):
        try:
            return self._queue.get(timeout=0.02 if self.timeout is None else min(self.timeout, 0.02))
        except queue.Empty:
            raise socket.timeout("timed out")

    def close(self):
        self.closed = True


class RfcommServerTests(unittest.TestCase):
    def start_server(self, config=None, approve=None, screen=None):
        config = config if config is not None else Config()
        backend = FakeBackend()
        system = FakeSystem()
        dispatcher = Dispatcher(backend, system, screen or ScreenStub())
        auth = AuthManager(config, approve=approve)
        events = []
        created = {}

        def factory(channel):
            listener = FakeListener(channel)
            created["listener"] = listener
            return listener

        server = RfcommServer(config, auth, dispatcher, on_event=events.append, listener_factory=factory)
        self.assertTrue(server.start())
        self.addCleanup(server.stop)
        return server, created["listener"], events, backend, system, config

    def connect(self, listener, address=ADDR):
        server_sock, client_sock = socket.socketpair()
        listener.push(server_sock, (address, 3))
        peer = Peer(client_sock)
        self.addCleanup(peer.close)
        return peer

    def test_start_uses_configured_channel_and_emits_listening(self):
        config = Config()
        config.set("channel", 9)
        server, listener, events, *_ = self.start_server(config=config)
        self.assertEqual(listener.channel, 9)
        self.assertTrue(server.listening)
        self.assertEqual(events[0].kind, "listening")
        self.assertIn("9", events[0].message)
        server.stop()
        self.assertFalse(server.listening)
        self.assertTrue(listener.closed)
        self.assertEqual(events[-1].kind, "stopped")

    def test_full_connection_over_accept_loop(self):
        config = Config()
        config.add_allowed_device(ADDR, "My Phone")
        server, listener, events, backend, system, _ = self.start_server(config=config)
        peer = self.connect(listener)
        peer.send({"t": "HELLO", "v": 1, "device": "My Phone"})
        self.assertEqual(peer.recv()["t"], "AUTH_OK")
        peer.send({"t": "MOUSE_MOVE", "dx": 4, "dy": 5})
        peer.send({"t": "PING"})
        self.assertEqual(peer.recv()["t"], "PONG")
        self.assertEqual(backend.calls, [("move_mouse", 4, 5)])
        self.assertTrue(wait_until(lambda: server.active_session is not None))

    def test_second_connection_rejected_as_busy(self):
        config = Config()
        config.add_allowed_device(ADDR, "Phone 1")
        config.add_allowed_device(OTHER_ADDR, "Phone 2")
        server, listener, events, *_ = self.start_server(config=config)
        first = self.connect(listener, ADDR)
        first.send({"t": "HELLO", "v": 1, "device": "Phone 1"})
        self.assertEqual(first.recv()["t"], "AUTH_OK")
        self.assertTrue(wait_until(lambda: server.active_session is not None))

        second = self.connect(listener, OTHER_ADDR)
        busy = second.recv()
        self.assertEqual(busy["code"], "BUSY")
        second.expect_eof()
        self.assertTrue(wait_until(lambda: any("이중 연결 거부" in e.message for e in events)))

        # After the first disconnects, the second can be served.
        first.send({"t": "BYE"})
        first.recv()
        self.assertTrue(wait_until(lambda: server.active_session is None))
        third = self.connect(listener, OTHER_ADDR)
        third.send({"t": "HELLO", "v": 1, "device": "Phone 2"})
        self.assertEqual(third.recv()["t"], "AUTH_OK")

    def test_approval_callback_runs_for_unknown_device(self):
        config = Config()
        asked = []
        server, listener, events, *_ = self.start_server(config=config, approve=lambda a, n: asked.append((a, n)) or True)
        peer = self.connect(listener, OTHER_ADDR)
        peer.send({"t": "HELLO", "v": 1, "device": "New Phone"})
        self.assertEqual(peer.recv()["t"], "AUTH_PENDING")
        self.assertEqual(peer.recv()["t"], "AUTH_OK")
        self.assertEqual(asked, [(OTHER_ADDR, "New Phone")])
        self.assertTrue(config.is_allowed(OTHER_ADDR))

    def test_start_failure_reports_error(self):
        config = Config()
        dispatcher = Dispatcher(FakeBackend(), FakeSystem(), ScreenStub())
        events = []

        def broken_factory(channel):
            raise OSError("Bluetooth radio is off")

        server = RfcommServer(config, AuthManager(config), dispatcher, on_event=events.append, listener_factory=broken_factory)
        self.assertFalse(server.start())
        self.assertFalse(server.listening)
        self.assertEqual(events[-1].kind, "error")
        self.assertIn("Bluetooth radio is off", events[-1].message)

    def test_stop_closes_active_connection(self):
        config = Config()
        config.add_allowed_device(ADDR, "Phone")
        server, listener, events, *_ = self.start_server(config=config)
        peer = self.connect(listener)
        peer.send({"t": "HELLO", "v": 1, "device": "Phone"})
        self.assertEqual(peer.recv()["t"], "AUTH_OK")
        server.stop()
        self.assertFalse(server.listening)
        peer.expect_eof(timeout=3.0)
        self.assertEqual(events[-1].kind, "stopped")


class OpenRfcommListenerTests(unittest.TestCase):
    def test_listener_binds_to_bdaddr_any_not_empty_string(self):
        from btremote import server as server_module

        fake_sock = mock.MagicMock()
        with mock.patch.object(server_module.socket, "socket", return_value=fake_sock) as sock_cls, \
                mock.patch.object(server_module.socket, "AF_BLUETOOTH", 31, create=True), \
                mock.patch.object(server_module.socket, "BTPROTO_RFCOMM", 3, create=True):
            result = open_rfcomm_listener(7)

        self.assertIs(result, fake_sock)
        sock_cls.assert_called_once_with(31, socket.SOCK_STREAM, 3)
        fake_sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        fake_sock.bind.assert_called_once_with(("00:00:00:00:00:00", 7))
        self.assertEqual(
            fake_sock.bind.call_args[0][0],
            (getattr(socket, "BDADDR_ANY", "00:00:00:00:00:00"), 7),
        )
        self.assertNotEqual(fake_sock.bind.call_args[0][0][0], "")
        fake_sock.listen.assert_called_once_with(1)

    def test_listener_closes_socket_when_bind_fails(self):
        from btremote import server as server_module

        fake_sock = mock.MagicMock()
        fake_sock.bind.side_effect = OSError("bad bluetooth address")
        with mock.patch.object(server_module.socket, "socket", return_value=fake_sock), \
                mock.patch.object(server_module.socket, "AF_BLUETOOTH", 31, create=True), \
                mock.patch.object(server_module.socket, "BTPROTO_RFCOMM", 3, create=True):
            with self.assertRaises(OSError):
                open_rfcomm_listener(7)

        fake_sock.close.assert_called_once_with()
        fake_sock.listen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
