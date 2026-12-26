import ctypes
import unittest

from helpers import make_dispatcher  # noqa: F401  (sets sys.path)

from btremote import actions, protocol
from btremote.input_backend import needs_clipboard
from btremote.system_control import (
    POWER_COMMANDS,
    SLEEP_ACTION,
    WindowsSystemControl,
    media_vk,
    power_command,
    volume_presses,
)
from btremote import windows_input
from btremote.windows_input import (
    KEYEVENTF_KEYUP,
    KEYEVENTF_UNICODE,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    MOUSEEVENTF_MOVE,
    MOUSEEVENTF_WHEEL,
    WindowsInputBackend,
    WHEEL_DELTA,
    click_flags,
    key_flags,
    unicode_units,
)


class FakeFunction:
    def __init__(self, impl):
        self.argtypes = None
        self.restype = None
        self._impl = impl
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self._impl(*args)


class FakeLib:
    def __init__(self, **functions):
        for name, impl in functions.items():
            setattr(self, name, FakeFunction(impl))


class VirtualKeyMapTests(unittest.TestCase):
    def test_vk_map_covers_exactly_the_python_whitelist(self):
        self.assertEqual(set(windows_input.VK_NAMES), set(actions.ALL_KEYS))
        self.assertEqual(len(set(windows_input.VK_NAMES.values())), len(windows_input.VK_NAMES))

    def test_expected_virtual_keys(self):
        vk = windows_input.VK_NAMES
        self.assertEqual(vk["CTRL"], 0x11)
        self.assertEqual(vk["ENTER"], 0x0D)
        self.assertEqual(vk["BACKSPACE"], 0x08)
        self.assertEqual(vk["DELETE"], 0x2E)
        self.assertEqual(vk["A"], 0x41)
        self.assertEqual(vk["Z"], 0x5A)
        self.assertEqual(vk["0"], 0x30)
        self.assertEqual(vk["9"], 0x39)
        self.assertEqual(vk["F12"], 0x7B)

    def test_extended_keys_are_known_keys(self):
        self.assertTrue(windows_input.EXTENDED_KEYS <= set(windows_input.VK_NAMES))
        self.assertIn("DELETE", windows_input.EXTENDED_KEYS)
        self.assertIn("LEFT", windows_input.EXTENDED_KEYS)
        self.assertNotIn("A", windows_input.EXTENDED_KEYS)

    def test_key_flags(self):
        self.assertEqual(key_flags("A", up=False), 0)
        self.assertEqual(key_flags("A", up=True), KEYEVENTF_KEYUP)
        self.assertEqual(key_flags("DELETE", up=False), windows_input.KEYEVENTF_EXTENDEDKEY)
        self.assertEqual(key_flags("DELETE", up=True), windows_input.KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP)

    def test_click_flags(self):
        self.assertEqual(click_flags("left"), (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))
        self.assertEqual(click_flags("right"), (windows_input.MOUSEEVENTF_RIGHTDOWN, windows_input.MOUSEEVENTF_RIGHTUP))
        self.assertEqual(click_flags("middle"), (windows_input.MOUSEEVENTF_MIDDLEDOWN, windows_input.MOUSEEVENTF_MIDDLEUP))
        with self.assertRaises(ValueError):
            click_flags("back")

    def test_unicode_units(self):
        self.assertEqual(unicode_units("Hi"), [0x48, 0x69])
        self.assertEqual(unicode_units("한"), [0xD55C])
        # U+1F600 GRINNING FACE -> surrogate pair D83D DE00
        self.assertEqual(unicode_units("\U0001F600"), [0xD83D, 0xDE00])

    def test_needs_clipboard(self):
        self.assertFalse(needs_clipboard("hello WORLD 123 !@#"))
        self.assertTrue(needs_clipboard("안녕하세요"))
        self.assertTrue(needs_clipboard("line\nbreak"))
        self.assertTrue(needs_clipboard("tab\there"))
        self.assertTrue(needs_clipboard("café"))


class SystemControlMapTests(unittest.TestCase):
    def test_volume_presses(self):
        self.assertEqual(volume_presses("up"), [0xAF, 0xAF])
        self.assertEqual(volume_presses("down"), [0xAE, 0xAE])
        self.assertEqual(volume_presses("mute"), [0xAD])
        with self.assertRaises(ValueError):
            volume_presses("loud")

    def test_media_codes(self):
        self.assertEqual(media_vk("play_pause"), 0xB3)
        self.assertEqual(media_vk("next"), 0xB0)
        self.assertEqual(media_vk("prev"), 0xB1)
        self.assertEqual(media_vk("stop"), 0xB2)
        with self.assertRaises(ValueError):
            media_vk("eject")

    def test_power_commands(self):
        self.assertEqual(power_command("shutdown"), ["shutdown", "/s", "/t", "0", "/f"])
        self.assertEqual(power_command("restart"), ["shutdown", "/r", "/t", "0", "/f"])
        self.assertIsNone(power_command("sleep"))
        self.assertEqual(set(POWER_COMMANDS) | {SLEEP_ACTION}, set(protocol.POWER_ACTIONS))
        with self.assertRaises(ValueError):
            power_command("format")

    def test_windows_system_control_uses_fakes(self):
        keybd = FakeLib(keybd_event=lambda *a: None)
        powrprof = FakeLib(SetSuspendState=lambda *a: 1)
        launched = []
        control = WindowsSystemControl(user32=keybd, powrprof=powrprof, popen=lambda cmd: launched.append(list(cmd)))

        control.volume("up")
        self.assertEqual(
            keybd.keybd_event.calls,
            [(0xAF, 0, 0, 0), (0xAF, 0, 2, 0), (0xAF, 0, 0, 0), (0xAF, 0, 2, 0)],
        )

        keybd.keybd_event.calls.clear()
        control.volume("mute")
        self.assertEqual(len(keybd.keybd_event.calls), 2)

        keybd.keybd_event.calls.clear()
        control.media("next")
        self.assertEqual(keybd.keybd_event.calls[0][0], 0xB0)

        control.power("shutdown")
        control.power("restart")
        self.assertEqual(launched, [["shutdown", "/s", "/t", "0", "/f"], ["shutdown", "/r", "/t", "0", "/f"]])

        control.power("sleep")
        self.assertEqual(powrprof.SetSuspendState.calls[0], (0, 1, 0))

        failing = WindowsSystemControl(user32=keybd, powrprof=FakeLib(SetSuspendState=lambda *a: 0), popen=lambda cmd: None)
        with self.assertRaises(OSError):
            failing.power("sleep")

        with self.assertRaises(ValueError):
            control.power("format")
        with self.assertRaises(ValueError):
            control.volume("loud")
        with self.assertRaises(ValueError):
            control.media("eject")


class WindowsInputBackendTests(unittest.TestCase):
    def make_backend(self):
        captured = []

        def send_input(count, array, size):
            for i in range(count):
                inp = array[i]
                if inp.type == windows_input.INPUT_MOUSE:
                    captured.append(("mouse", inp.mi.dx, inp.mi.dy, inp.mi.mouseData, inp.mi.dwFlags))
                else:
                    captured.append(("key", inp.ki.wVk, inp.ki.wScan, inp.ki.dwFlags))
            return count

        scratch = ctypes.create_string_buffer(4096)
        pointer = ctypes.addressof(scratch)

        user32 = FakeLib(
            SendInput=send_input,
            OpenClipboard=lambda hwnd: 1,
            EmptyClipboard=lambda: 1,
            SetClipboardData=lambda fmt, handle: 1,
            CloseClipboard=lambda: 1,
        )
        kernel32 = FakeLib(
            GlobalAlloc=lambda flags, size: 0x1000,
            GlobalLock=lambda handle: pointer,
            GlobalUnlock=lambda handle: 1,
        )
        backend = WindowsInputBackend(user32=user32, kernel32=kernel32, paste_delay=0.0, double_click_delay=0.0)
        backend._scratch = scratch  # keep the fake clipboard buffer alive
        return backend, captured, user32, kernel32

    def test_move_mouse_is_relative(self):
        backend, captured, _, _ = self.make_backend()
        backend.move_mouse(15, -9)
        self.assertEqual(captured, [("mouse", 15, -9, 0, MOUSEEVENTF_MOVE)])
        captured.clear()
        backend.move_mouse(0, 0)
        self.assertEqual(captured, [])

    def test_clicks(self):
        backend, captured, _, _ = self.make_backend()
        backend.click("left")
        self.assertEqual(captured, [
            ("mouse", 0, 0, 0, MOUSEEVENTF_LEFTDOWN),
            ("mouse", 0, 0, 0, MOUSEEVENTF_LEFTUP),
        ])
        captured.clear()
        backend.double_click("right")
        self.assertEqual(len(captured), 4)
        self.assertEqual(captured[0][4], windows_input.MOUSEEVENTF_RIGHTDOWN)
        self.assertEqual(captured[2][4], windows_input.MOUSEEVENTF_RIGHTDOWN)
        with self.assertRaises(ValueError):
            backend.click("back")

    def test_scroll_uses_wheel_delta(self):
        backend, captured, _, _ = self.make_backend()
        backend.scroll(3)
        self.assertEqual(captured, [("mouse", 0, 0, 3 * WHEEL_DELTA, MOUSEEVENTF_WHEEL)])
        captured.clear()
        backend.scroll(-1)
        self.assertEqual(captured[0][3], 0xFFFFFFFF - WHEEL_DELTA + 1)
        self.assertEqual(captured[0][4], MOUSEEVENTF_WHEEL)
        captured.clear()
        backend.scroll(0)
        self.assertEqual(captured, [])

    def test_press_keys_modifiers_wrap_final_key(self):
        backend, captured, _, _ = self.make_backend()
        backend.press_keys(["CTRL", "V"])
        self.assertEqual(captured, [
            ("key", 0x11, 0, 0),
            ("key", 0x56, 0, 0),
            ("key", 0x56, 0, KEYEVENTF_KEYUP),
            ("key", 0x11, 0, KEYEVENTF_KEYUP),
        ])
        captured.clear()
        backend.press_keys(["ALT", "TAB"])
        self.assertEqual([c[1] for c in captured], [0x12, 0x09, 0x09, 0x12])
        captured.clear()
        backend.press_keys(["DELETE"])
        self.assertEqual(captured[0][3], windows_input.KEYEVENTF_EXTENDEDKEY)
        with self.assertRaises(ValueError):
            backend.press_keys(["CTRL", "NOPE"])
        with self.assertRaises(ValueError):
            backend.press_keys(["not a key"])

    def test_type_ascii_uses_unicode_key_events(self):
        backend, captured, _, _ = self.make_backend()
        backend.type_text("ab")
        self.assertEqual(captured, [
            ("key", 0, ord("a"), KEYEVENTF_UNICODE),
            ("key", 0, ord("a"), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
            ("key", 0, ord("b"), KEYEVENTF_UNICODE),
            ("key", 0, ord("b"), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
        ])

    def test_type_korean_uses_clipboard_and_ctrl_v(self):
        backend, captured, user32, kernel32 = self.make_backend()
        backend.type_text("안녕")
        self.assertEqual(len(user32.OpenClipboard.calls), 1)
        self.assertEqual(user32.SetClipboardData.calls[0][0], 13)  # CF_UNICODETEXT
        self.assertEqual(len(kernel32.GlobalAlloc.calls), 1)
        self.assertEqual(captured, [
            ("key", 0x11, 0, 0),
            ("key", 0x56, 0, 0),
            ("key", 0x56, 0, KEYEVENTF_KEYUP),
            ("key", 0x11, 0, KEYEVENTF_KEYUP),
        ])

    def test_clipboard_pointer_contains_utf16_text(self):
        scratch = ctypes.create_string_buffer(4096)

        def send_input(count, array, size):
            return count

        user32 = FakeLib(SendInput=send_input, OpenClipboard=lambda h: 1, EmptyClipboard=lambda: 1,
                         SetClipboardData=lambda fmt, handle: 1, CloseClipboard=lambda: 1)
        kernel32 = FakeLib(GlobalAlloc=lambda f, s: s, GlobalLock=lambda h: ctypes.addressof(scratch), GlobalUnlock=lambda h: 1)
        backend = WindowsInputBackend(user32=user32, kernel32=kernel32, paste_delay=0.0)
        backend.type_text("한글")
        self.assertEqual(ctypes.wstring_at(ctypes.addressof(scratch)), "한글")
        self.assertEqual(kernel32.GlobalAlloc.calls[0][1], ctypes.sizeof(ctypes.create_unicode_buffer("한글")))


if __name__ == "__main__":
    unittest.main()
