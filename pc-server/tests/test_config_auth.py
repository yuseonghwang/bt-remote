import json
import tempfile
import unittest
from pathlib import Path

from helpers import make_dispatcher  # noqa: F401  (sets sys.path)
from btremote import protocol
from btremote.auth import AuthManager
from btremote.config import Config, normalize_address


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = Config()
        self.assertEqual(cfg.get("channel"), 3)
        self.assertEqual(cfg.get("pair_pin"), "")
        self.assertEqual(cfg.allowed_devices(), [])
        self.assertFalse(cfg.is_allowed("AA:BB:CC:DD:EE:FF"))

    def test_sanitizes_values(self):
        cfg = Config(data={
            "channel": 99,
            "pair_pin": "12ab34",
            "screen_max_width": 99999,
            "screen_quality": 1,
            "confirm_timeout_seconds": 1,
            "allowed_devices": [
                {"address": "aa:bb:cc:dd:ee:01", "name": " Phone "},
                {"address": "AA-BB-CC-DD-EE-01", "name": "dup"},
                "aa:bb:cc:dd:ee:02",
                {"address": "", "name": "bad"},
                123,
            ],
        })
        self.assertEqual(cfg.get("channel"), 30)
        self.assertEqual(cfg.get("pair_pin"), "1234")
        self.assertEqual(cfg.get("screen_max_width"), 1920)
        self.assertEqual(cfg.get("screen_quality"), 10)
        self.assertEqual(cfg.get("confirm_timeout_seconds"), 5)
        devices = cfg.allowed_devices()
        self.assertEqual([d["address"] for d in devices], ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"])
        self.assertEqual(devices[0]["name"], "Phone")

    def test_short_pin_dropped(self):
        cfg = Config()
        cfg.set("pair_pin", "12")
        self.assertEqual(cfg.get("pair_pin"), "")
        cfg.set("pair_pin", "123456")
        self.assertEqual(cfg.get("pair_pin"), "123456")

    def test_unknown_key_raises(self):
        cfg = Config()
        with self.assertRaises(KeyError):
            cfg.set("nope", 1)

    def test_add_remove_allowed_device(self):
        cfg = Config()
        self.assertTrue(cfg.add_allowed_device("aa:bb:cc:dd:ee:ff", "My Phone"))
        self.assertFalse(cfg.add_allowed_device("AA:BB:CC:DD:EE:FF", "Again"))
        self.assertTrue(cfg.is_allowed("AA:BB:CC:DD:EE:FF"))
        self.assertTrue(cfg.remove_allowed_device("aa:bb:cc:dd:ee:ff"))
        self.assertFalse(cfg.remove_allowed_device("aa:bb:cc:dd:ee:ff"))
        self.assertFalse(cfg.is_allowed("AA:BB:CC:DD:EE:FF"))

    def test_add_existing_without_name_fills_name(self):
        cfg = Config()
        cfg.add_allowed_device("AA:BB:CC:DD:EE:FF", "")
        cfg.add_allowed_device("AA:BB:CC:DD:EE:FF", "Pixel")
        self.assertEqual(cfg.allowed_devices()[0]["name"], "Pixel")

    def test_save_and_reload_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "config.json"
            cfg = Config(path)
            cfg.set("channel", 7)
            cfg.set("pair_pin", "654321")
            cfg.add_allowed_device("11:22:33:44:55:66", "Phone")
            self.assertTrue(cfg.save())
            self.assertTrue(path.exists())
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["channel"], 7)
            reloaded = Config(path)
            self.assertEqual(reloaded.get("channel"), 7)
            self.assertEqual(reloaded.get("pair_pin"), "654321")
            self.assertTrue(reloaded.is_allowed("11:22:33:44:55:66"))

    def test_broken_file_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{broken json", encoding="utf-8")
            cfg = Config(path)
            self.assertEqual(cfg.get("channel"), 3)

    def test_save_without_path_returns_false(self):
        self.assertFalse(Config().save())

    def test_normalize_address(self):
        self.assertEqual(normalize_address(" aa-bb-cc-dd-ee-ff "), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_address(None), "")


class AuthTests(unittest.TestCase):
    ADDR = "AA:BB:CC:DD:EE:01"

    def hello(self, **extra):
        msg = {"t": "HELLO", "v": protocol.PROTOCOL_VERSION, "device": "Test Phone"}
        msg.update(extra)
        return msg

    def test_allowed_device_accepted_without_prompt(self):
        cfg = Config()
        cfg.add_allowed_device(self.ADDR, "Test Phone")
        approve_calls = []
        auth = AuthManager(cfg, approve=lambda a, n: approve_calls.append(a) or True)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertTrue(result.ok)
        self.assertEqual(result.via, "allowed")
        self.assertEqual(approve_calls, [])

    def test_unknown_device_approved_and_remembered(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = Config(path)
            pending = []
            auth = AuthManager(cfg, approve=lambda a, n: True)
            result = auth.authenticate(self.hello(), self.ADDR, on_pending=lambda a, n: pending.append((a, n)))
            self.assertTrue(result.ok)
            self.assertEqual(result.via, "approval")
            self.assertEqual(pending, [(self.ADDR, "Test Phone")])
            self.assertTrue(cfg.is_allowed(self.ADDR))
            self.assertTrue(path.exists(), "approval should persist the device list")
            # Second connection is accepted silently as an allowed device.
            again = AuthManager(cfg, approve=None).authenticate(self.hello(), self.ADDR)
            self.assertTrue(again.ok)
            self.assertEqual(again.via, "allowed")

    def test_unknown_device_denied_by_user(self):
        cfg = Config()
        auth = AuthManager(cfg, approve=lambda a, n: False)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "APPROVAL_DENIED")
        self.assertFalse(cfg.is_allowed(self.ADDR))

    def test_unknown_device_without_gui_is_denied(self):
        cfg = Config()
        auth = AuthManager(cfg, approve=None)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "DEVICE_NOT_ALLOWED")

    def test_approval_callback_exception_is_denied(self):
        cfg = Config()

        def boom(address, name):
            raise RuntimeError("dialog crashed")

        auth = AuthManager(cfg, approve=boom)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "APPROVAL_DENIED")

    def test_pin_flow(self):
        cfg = Config()
        cfg.set("pair_pin", "246810")
        approve_calls = []
        auth = AuthManager(cfg, approve=lambda a, n: approve_calls.append(a) or True)
        wrong = auth.authenticate(self.hello(pin="000000"), self.ADDR)
        self.assertFalse(wrong.ok)
        self.assertEqual(wrong.reason, "PIN_MISMATCH")
        missing = auth.authenticate(self.hello(), self.ADDR)
        self.assertFalse(missing.ok)
        self.assertEqual(missing.reason, "PIN_MISMATCH")
        ok = auth.authenticate(self.hello(pin=" 246810 "), self.ADDR)
        self.assertTrue(ok.ok)
        self.assertEqual(ok.via, "pin")
        self.assertEqual(approve_calls, [], "PIN mode must never open the approval dialog")
        self.assertTrue(cfg.is_allowed(self.ADDR))

    def test_pin_wrong_type_rejected(self):
        cfg = Config()
        cfg.set("pair_pin", "123456")
        auth = AuthManager(cfg, approve=None)
        result = auth.authenticate(self.hello(pin=123456), self.ADDR)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "PIN_MISMATCH")

    def test_allowed_device_still_works_when_pin_changes(self):
        cfg = Config()
        cfg.add_allowed_device(self.ADDR, "Trusted")
        cfg.set("pair_pin", "999999")
        auth = AuthManager(cfg, approve=None)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertTrue(result.ok)
        self.assertEqual(result.via, "allowed")

    def test_version_mismatch_rejected(self):
        cfg = Config()
        cfg.add_allowed_device(self.ADDR, "Trusted")
        auth = AuthManager(cfg, approve=None)
        self.assertEqual(auth.authenticate({"t": "HELLO", "v": 2}, self.ADDR).reason, "VERSION_UNSUPPORTED")
        self.assertEqual(auth.authenticate({"t": "HELLO", "v": True}, self.ADDR).reason, "VERSION_UNSUPPORTED")
        self.assertEqual(auth.authenticate({"t": "HELLO"}, self.ADDR).reason, "VERSION_UNSUPPORTED")

    def test_non_hello_rejected(self):
        auth = AuthManager(Config(), approve=None)
        self.assertEqual(auth.authenticate({"t": "PING"}, self.ADDR).reason, "PROTOCOL_ERROR")
        self.assertEqual(auth.authenticate("HELLO", self.ADDR).reason, "PROTOCOL_ERROR")

    def test_blank_address_rejected(self):
        auth = AuthManager(Config(), approve=lambda a, n: True)
        self.assertEqual(auth.authenticate(self.hello(), "").reason, "DEVICE_NOT_ALLOWED")

    def test_remember_disabled_does_not_store(self):
        cfg = Config()
        cfg.set("remember_devices", False)
        auth = AuthManager(cfg, approve=lambda a, n: True)
        result = auth.authenticate(self.hello(), self.ADDR)
        self.assertTrue(result.ok)
        self.assertFalse(cfg.is_allowed(self.ADDR))

    def test_device_name_is_trimmed_and_bounded(self):
        cfg = Config()
        seen = []
        auth = AuthManager(cfg, approve=lambda a, n: seen.append(n) or True)
        auth.authenticate(self.hello(device="  " + "x" * 100 + "  "), self.ADDR)
        self.assertEqual(len(seen[0]), 64)


if __name__ == "__main__":
    unittest.main()
