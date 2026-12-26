import unittest

from helpers import FakeBackend, FakeClock, FakeSystem, make_ctx, make_dispatcher
from btremote import protocol
from btremote.actions import (
    CloseReply,
    CommandError,
    ImageReply,
    JsonReply,
    MAX_MOUSE_DELTA,
    MAX_SCROLL_AMOUNT,
    MAX_TEXT_LENGTH,
    NAMED_KEYS,
    normalize_key_combo,
    validate_text,
)
from btremote.screen import ScreenCapturer


class FakeScreen:
    def __init__(self):
        self.requests = []
        self.fail = None

    def capture(self, width=None, quality=None, seq=0):
        if self.fail:
            raise RuntimeError(self.fail)
        self.requests.append({"width": width, "quality": quality, "seq": seq})
        meta = {"t": "SCREEN", "ok": True, "seq": seq, "w": width or 960, "h": 540, "quality": quality or 55, "bytes": 4}
        return meta, b"\xff\xd8\xff\xd9"


class DispatchBase(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen()
        self.dispatcher, self.backend, self.system = make_dispatcher(screen=self.screen)
        self.ctx = make_ctx()

    def send(self, msg, ctx=None):
        return self.dispatcher.handle(msg, ctx or self.ctx)

    def assertError(self, msg, code, ctx=None):
        ctx = ctx or self.ctx
        with self.assertRaises(CommandError) as c:
            self.dispatcher.handle(msg, ctx)
        self.assertEqual(c.exception.code, code, "message=%r" % (msg,))
        return c.exception


class AuthGuardTests(DispatchBase):
    def test_unauthenticated_commands_rejected(self):
        unauth = make_ctx(authenticated=False)
        for msg in (
            {"t": "MOUSE_CLICK", "button": "left"},
            {"t": "TEXT", "text": "hi"},
            {"t": "POWER_REQ", "action": "shutdown"},
            {"t": "SCREEN", "seq": 1},
            {"t": "VOLUME", "action": "up"},
        ):
            self.assertError(msg, "NOT_AUTHENTICATED", ctx=unauth)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(self.system.calls, [])
        self.assertEqual(self.screen.requests, [])

    def test_unknown_command(self):
        self.assertError({"t": "FORMAT_DISK"}, "UNKNOWN_COMMAND")
        self.assertError({"x": 1}, "BAD_MESSAGE")

    def test_hello_is_not_a_dispatcher_command(self):
        self.assertError({"t": "HELLO", "v": 1}, "UNEXPECTED_COMMAND")

    def test_missing_type_rejected(self):
        with self.assertRaises(CommandError) as c:
            self.dispatcher.handle({}, self.ctx)
        self.assertEqual(c.exception.code, "BAD_MESSAGE")


class MouseTests(DispatchBase):
    def test_mouse_move(self):
        replies = self.send({"t": "MOUSE_MOVE", "dx": 12, "dy": -7})
        self.assertEqual(replies, [])
        self.assertEqual(self.backend.calls, [("move_mouse", 12, -7)])

    def test_zero_move_is_ignored(self):
        self.send({"t": "MOUSE_MOVE", "dx": 0, "dy": 0})
        self.assertEqual(self.backend.calls, [])

    def test_mouse_move_limits(self):
        self.send({"t": "MOUSE_MOVE", "dx": MAX_MOUSE_DELTA, "dy": -MAX_MOUSE_DELTA})
        self.assertError({"t": "MOUSE_MOVE", "dx": MAX_MOUSE_DELTA + 1, "dy": 0}, "OUT_OF_RANGE")
        self.assertError({"t": "MOUSE_MOVE", "dx": 0, "dy": -MAX_MOUSE_DELTA - 1}, "OUT_OF_RANGE")

    def test_mouse_move_rejects_wrong_types(self):
        self.assertError({"t": "MOUSE_MOVE", "dx": "5", "dy": 0}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_MOVE", "dx": 1.5, "dy": 0}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_MOVE", "dx": True, "dy": 0}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_MOVE", "dx": None, "dy": 0}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_MOVE", "dy": 1}, "BAD_FIELD")

    def test_clicks(self):
        self.send({"t": "MOUSE_CLICK", "button": "left"})
        self.send({"t": "MOUSE_CLICK", "button": "right"})
        self.send({"t": "MOUSE_CLICK", "button": "middle"})
        self.send({"t": "MOUSE_DOUBLE", "button": "left"})
        self.assertEqual(
            self.backend.calls,
            [
                ("click", "left"),
                ("click", "right"),
                ("click", "middle"),
                ("double_click", "left"),
            ],
        )
        self.assertError({"t": "MOUSE_CLICK", "button": "back"}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_CLICK"}, "BAD_FIELD")
        self.assertError({"t": "MOUSE_DOUBLE", "button": 1}, "BAD_FIELD")

    def test_scroll(self):
        self.send({"t": "MOUSE_SCROLL", "amount": 3})
        self.send({"t": "MOUSE_SCROLL", "amount": -2})
        self.assertEqual(self.backend.calls, [("scroll", 3), ("scroll", -2)])
        self.assertError({"t": "MOUSE_SCROLL", "amount": MAX_SCROLL_AMOUNT + 1}, "OUT_OF_RANGE")
        self.assertError({"t": "MOUSE_SCROLL", "amount": 1.0}, "BAD_FIELD")
        self.send({"t": "MOUSE_SCROLL", "amount": 0})
        self.assertEqual(len(self.backend.calls), 2)


class KeyboardTests(DispatchBase):
    def test_text_ascii_and_korean(self):
        self.send({"t": "TEXT", "text": "hello world"})
        self.send({"t": "TEXT", "text": "안녕하세요"})
        self.assertEqual(self.backend.calls, [("type_text", "hello world"), ("type_text", "안녕하세요")])

    def test_text_newlines_normalised(self):
        self.send({"t": "TEXT", "text": "line1\r\nline2\rline3"})
        self.assertEqual(self.backend.calls[-1], ("type_text", "line1\nline2\nline3"))

    def test_text_validation(self):
        self.assertError({"t": "TEXT"}, "BAD_FIELD")
        self.assertError({"t": "TEXT", "text": ""}, "BAD_FIELD")
        self.assertError({"t": "TEXT", "text": 123}, "BAD_FIELD")
        self.assertError({"t": "TEXT", "text": "a" * (MAX_TEXT_LENGTH + 1)}, "OUT_OF_RANGE")
        self.assertError({"t": "TEXT", "text": "bad\x00null"}, "BAD_FIELD")
        self.assertError({"t": "TEXT", "text": "esc\x1b[31m"}, "BAD_FIELD")
        self.assertError({"t": "TEXT", "text": "del\x7f"}, "BAD_FIELD")
        self.assertEqual(validate_text("탭\t허용"), "탭\t허용")

    def test_key_combos_normalised(self):
        self.assertEqual(normalize_key_combo(["ctrl", "c"]), ["CTRL", "C"])
        self.assertEqual(normalize_key_combo(["SHIFT", "CTRL", "ESC"]), ["CTRL", "SHIFT", "ESC"])
        self.assertEqual(normalize_key_combo(["alt", "tab"]), ["ALT", "TAB"])
        self.assertEqual(normalize_key_combo(["ENTER"]), ["ENTER"])
        self.assertEqual(normalize_key_combo(["win", "d"]), ["WIN", "D"])
        self.assertEqual(normalize_key_combo(["CTRL", "SHIFT", "ESC"]), ["CTRL", "SHIFT", "ESC"])

    def test_key_command_reaches_backend(self):
        self.send({"t": "KEY", "keys": ["CTRL", "V"]})
        self.send({"t": "KEY", "keys": ["alt", "tab"]})
        self.send({"t": "KEY", "keys": ["ENTER"]})
        self.assertEqual(
            self.backend.calls,
            [("press_keys", ["CTRL", "V"]), ("press_keys", ["ALT", "TAB"]), ("press_keys", ["ENTER"])],
        )

    def test_key_validation(self):
        for bad in (
            [],
            "CTRL+C",
            ["CTRL"],
            ["CTRL", "CTRL", "C"],
            ["CTRL", "ALT", "SHIFT", "WIN", "A"],
            ["C", "CTRL"],
            ["UNKNOWN"],
            ["F13"],
            ["CTRL", 3],
            None,
        ):
            with self.assertRaises(CommandError, msg="keys=%r" % (bad,)):
                normalize_key_combo(bad)
        self.assertError({"t": "KEY", "keys": ["CTRL", "NOPE"]}, "UNKNOWN_KEY")
        self.assertError({"t": "KEY"}, "BAD_FIELD")

    def test_whitelist_contains_expected_keys(self):
        for name in ("ENTER", "BACKSPACE", "DELETE", "TAB", "ESC", "A", "Z", "0", "9", "F1", "F12", "PAGEUP"):
            self.assertIn(name, NAMED_KEYS)
        for mod in ("CTRL", "ALT", "SHIFT", "WIN"):
            self.assertNotIn(mod, NAMED_KEYS)


class SystemControlTests(DispatchBase):
    def test_volume_and_media(self):
        for action in protocol.VOLUME_ACTIONS:
            self.send({"t": "VOLUME", "action": action})
        for action in protocol.MEDIA_ACTIONS:
            self.send({"t": "MEDIA", "action": action})
        self.assertEqual(
            self.system.calls,
            [("volume", a) for a in protocol.VOLUME_ACTIONS] + [("media", a) for a in protocol.MEDIA_ACTIONS],
        )

    def test_invalid_actions(self):
        self.assertError({"t": "VOLUME", "action": "max"}, "BAD_FIELD")
        self.assertError({"t": "MEDIA", "action": "rewind"}, "BAD_FIELD")

    def test_power_requires_two_step_with_nonce(self):
        replies = self.send({"t": "POWER_REQ", "action": "shutdown"})
        self.assertEqual(len(replies), 1)
        self.assertIsInstance(replies[0], JsonReply)
        challenge = replies[0].message
        self.assertEqual(challenge["t"], "POWER_CHALLENGE")
        self.assertEqual(challenge["action"], "shutdown")
        self.assertEqual(challenge["expires_in"], 30)
        nonce = challenge["nonce"]
        self.assertEqual(self.system.calls, [], "POWER_REQ alone must not execute anything")

        replies = self.send({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce})
        self.assertEqual(replies[0].message, {"t": "RESULT", "for": "POWER", "ok": True, "action": "shutdown"})
        self.assertEqual(self.system.calls, [("power", "shutdown")])

        # Same confirmation replayed -> rejected, nothing executed twice.
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce}, "CHALLENGE_INVALID")
        self.assertEqual(self.system.calls, [("power", "shutdown")])

    def test_power_without_request_rejected(self):
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": "abc"}, "CHALLENGE_INVALID")
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True}, "CHALLENGE_REQUIRED")
        self.assertEqual(self.system.calls, [])

    def test_power_without_confirm_flag_rejected(self):
        nonce = self.send({"t": "POWER_REQ", "action": "restart"})[0].message["nonce"]
        for bad in ({}, {"confirm": False}, {"confirm": "true"}, {"confirm": 1}):
            msg = {"t": "POWER", "action": "restart", "nonce": nonce}
            msg.update(bad)
            self.assertError(msg, "CONFIRM_REQUIRED")
        self.assertEqual(self.system.calls, [])

    def test_power_action_mismatch_rejected(self):
        nonce = self.send({"t": "POWER_REQ", "action": "sleep"})[0].message["nonce"]
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce}, "CHALLENGE_MISMATCH")
        self.assertEqual(self.system.calls, [])

    def test_power_challenge_expires(self):
        clock = FakeClock()
        ctx = make_ctx(ttl=15.0, clock=clock)
        nonce = self.send({"t": "POWER_REQ", "action": "shutdown"}, ctx=ctx)[0].message["nonce"]
        clock.advance(16.0)
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce}, "CHALLENGE_INVALID", ctx=ctx)
        self.assertEqual(self.system.calls, [])

    def test_power_challenge_is_per_session(self):
        other = make_ctx()
        nonce = self.send({"t": "POWER_REQ", "action": "shutdown"})[0].message["nonce"]
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce}, "CHALLENGE_INVALID", ctx=other)
        self.assertEqual(self.system.calls, [])

    def test_invalid_power_action(self):
        self.assertError({"t": "POWER_REQ", "action": "hibernate"}, "BAD_FIELD")
        self.assertError({"t": "POWER", "action": "hibernate", "confirm": True, "nonce": "x"}, "BAD_FIELD")

    def test_power_failure_reported(self):
        self.system.fail = "access denied"
        nonce = self.send({"t": "POWER_REQ", "action": "shutdown"})[0].message["nonce"]
        self.assertError({"t": "POWER", "action": "shutdown", "confirm": True, "nonce": nonce}, "ACTION_FAILED")


class ScreenAndMiscTests(DispatchBase):
    def test_screen_request_returns_image_reply(self):
        replies = self.send({"t": "SCREEN", "seq": 7, "width": 640, "quality": 40})
        self.assertEqual(len(replies), 1)
        self.assertIsInstance(replies[0], ImageReply)
        self.assertEqual(self.screen.requests, [{"width": 640, "quality": 40, "seq": 7}])
        self.assertEqual(replies[0].meta["seq"], 7)
        self.assertTrue(replies[0].data.startswith(b"\xff\xd8"))

    def test_screen_defaults_used(self):
        self.send({"t": "SCREEN"})
        self.assertEqual(self.screen.requests, [{"width": 960, "quality": 55, "seq": 0}])

    def test_screen_validation(self):
        self.assertError({"t": "SCREEN", "width": 50}, "OUT_OF_RANGE")
        self.assertError({"t": "SCREEN", "width": 99999}, "OUT_OF_RANGE")
        self.assertError({"t": "SCREEN", "quality": 0}, "OUT_OF_RANGE")
        self.assertError({"t": "SCREEN", "quality": "high"}, "BAD_FIELD")
        self.assertError({"t": "SCREEN", "seq": -1}, "OUT_OF_RANGE")
        self.assertError({"t": "SCREEN", "seq": True}, "BAD_FIELD")

    def test_screen_failure_reported(self):
        self.screen.fail = "no monitor"
        self.assertError({"t": "SCREEN"}, "SCREEN_FAILED")

    def test_screen_unavailable(self):
        dispatcher, _, _ = make_dispatcher(screen=None)
        with self.assertRaises(CommandError) as c:
            dispatcher.handle({"t": "SCREEN"}, self.ctx)
        self.assertEqual(c.exception.code, "SCREEN_UNAVAILABLE")

    def test_ping_and_bye(self):
        replies = self.send({"t": "PING"})
        self.assertEqual(replies[0].message, {"t": "PONG", "ts": 1700000000})
        replies = self.send({"t": "BYE"})
        self.assertIsInstance(replies[0], CloseReply)

    def test_backend_failure_is_reported_not_raised(self):
        self.backend.fail = "driver problem"
        self.system.fail = "driver problem"
        self.assertError({"t": "MOUSE_CLICK", "button": "left"}, "ACTION_FAILED")
        self.assertError({"t": "VOLUME", "action": "up"}, "ACTION_FAILED")

    def test_real_screen_capturer_with_fake_grabber(self):
        from PIL import Image

        grabber = ScreenCapturer(grabber=lambda: Image.new("RGB", (1280, 720), (20, 40, 60)), default_width=640, default_quality=50)
        dispatcher, _, _ = make_dispatcher(screen=grabber)
        replies = dispatcher.handle({"t": "SCREEN", "seq": 3}, self.ctx)
        meta = replies[0].meta
        self.assertEqual(meta["w"], 960)  # dispatcher default width (960)
        self.assertEqual(meta["h"], 540)
        self.assertEqual(meta["src_w"], 1280)
        self.assertEqual(meta["seq"], 3)
        self.assertEqual(replies[0].data[:2], b"\xff\xd8")


if __name__ == "__main__":
    unittest.main()
