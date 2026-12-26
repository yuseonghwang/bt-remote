"""Windows mouse/keyboard backend built on ``SendInput`` (ctypes only).

No third-party automation package is required. Text without non-ASCII
characters is typed with ``KEYEVENTF_UNICODE`` key events; text containing
Hangul (or anything outside printable ASCII) is placed on the clipboard and
pasted with Ctrl+V, which is the reliable way to type Korean into Windows apps.
"""
from __future__ import annotations

import ctypes
import sys
import time
from typing import Dict, List, Sequence, Tuple

from .input_backend import InputBackend, needs_clipboard

# --- virtual-key codes -------------------------------------------------------

_VK_SPECIAL: Dict[str, int] = {
    "CTRL": 0x11,
    "ALT": 0x12,
    "SHIFT": 0x10,
    "WIN": 0x5B,
    "ENTER": 0x0D,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "TAB": 0x09,
    "ESC": 0x1B,
    "SPACE": 0x20,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "PRINTSCREEN": 0x2C,
    "INSERT": 0x2D,
    "CAPSLOCK": 0x14,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}

VK_NAMES: Dict[str, int] = dict(_VK_SPECIAL)
VK_NAMES.update({chr(code): code for code in range(0x41, 0x5B)})  # A-Z
VK_NAMES.update({str(digit): 0x30 + digit for digit in range(10)})  # 0-9

# Keys that Windows treats as "extended" (need KEYEVENTF_EXTENDEDKEY).
EXTENDED_KEYS = frozenset(
    {"DELETE", "UP", "DOWN", "LEFT", "RIGHT", "HOME", "END", "PAGEUP", "PAGEDOWN", "INSERT", "PRINTSCREEN", "WIN"}
)

# --- SendInput constants -----------------------------------------------------

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_BUTTON_FLAGS: Dict[str, Tuple[int, int]] = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

_structures = None


def click_flags(button: str) -> Tuple[int, int]:
    """(down_flag, up_flag) for a button name; raises ValueError otherwise."""
    try:
        return _BUTTON_FLAGS[button]
    except KeyError:
        raise ValueError("unknown mouse button: %r" % (button,))


def key_flags(name: str, up: bool) -> int:
    flags = KEYEVENTF_KEYUP if up else 0
    if name in EXTENDED_KEYS:
        flags |= KEYEVENTF_EXTENDEDKEY
    return flags


def unicode_units(text: str) -> List[int]:
    """UTF-16 code units for KEYEVENTF_UNICODE (handles surrogate pairs)."""
    units: List[int] = []
    for ch in text:
        code = ord(ch)
        if code > 0xFFFF:
            code -= 0x10000
            units.append(0xD800 + (code >> 10))
            units.append(0xDC00 + (code & 0x3FF))
        else:
            units.append(code)
    return units


def _load_structures():
    """Build the Win32 INPUT structs (done lazily; needs Windows wintypes)."""
    global _structures
    if _structures is not None:
        return _structures
    from ctypes import wintypes

    ulong_ptr = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]

    _structures = {
        "INPUT": INPUT,
        "INPUTUNION": INPUTUNION,
        "MOUSEINPUT": MOUSEINPUT,
        "KEYBDINPUT": KEYBDINPUT,
        "HARDWAREINPUT": HARDWAREINPUT,
    }
    return _structures


class WindowsInputBackend(InputBackend):
    """Sends mouse and keyboard input through user32.SendInput."""

    def __init__(
        self,
        user32=None,
        kernel32=None,
        paste_delay: float = 0.06,
        double_click_delay: float = 0.06,
    ) -> None:
        if user32 is None:
            if sys.platform != "win32":
                raise RuntimeError("WindowsInputBackend can only run on Windows")
            user32 = ctypes.WinDLL("user32", use_last_error=True)
        if kernel32 is None:
            if sys.platform != "win32":
                raise RuntimeError("WindowsInputBackend can only run on Windows")
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32 = user32
        self._kernel32 = kernel32
        self._paste_delay = paste_delay
        self._double_click_delay = double_click_delay
        structures = _load_structures()
        self._INPUT = structures["INPUT"]
        self._INPUTUNION = structures["INPUTUNION"]
        self._MOUSEINPUT = structures["MOUSEINPUT"]
        self._KEYBDINPUT = structures["KEYBDINPUT"]
        self._user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(self._INPUT), ctypes.c_int]
        self._user32.SendInput.restype = ctypes.c_uint

    # -- low level -----------------------------------------------------------
    def _send(self, *inputs) -> int:
        array = (self._INPUT * len(inputs))(*inputs)
        return int(self._user32.SendInput(len(inputs), array, ctypes.sizeof(self._INPUT)))

    def _mouse_input(self, dx: int = 0, dy: int = 0, data: int = 0, flags: int = 0):
        return self._INPUT(
            type=INPUT_MOUSE,
            u=self._INPUTUNION(mi=self._MOUSEINPUT(dx, dy, ctypes.c_uint32(data).value, flags, 0, 0)),
        )

    def _key_input(self, vk: int = 0, scan: int = 0, flags: int = 0):
        return self._INPUT(type=INPUT_KEYBOARD, u=self._INPUTUNION(ki=self._KEYBDINPUT(vk, scan, flags, 0, 0)))

    # -- InputBackend ----------------------------------------------------------
    def move_mouse(self, dx: int, dy: int) -> None:
        if dx == 0 and dy == 0:
            return
        self._send(self._mouse_input(dx=int(dx), dy=int(dy), flags=MOUSEEVENTF_MOVE))

    def click(self, button: str) -> None:
        down, up = click_flags(button)
        self._send(self._mouse_input(flags=down), self._mouse_input(flags=up))

    def double_click(self, button: str) -> None:
        down, up = click_flags(button)
        self._send(self._mouse_input(flags=down), self._mouse_input(flags=up))
        time.sleep(self._double_click_delay)
        self._send(self._mouse_input(flags=down), self._mouse_input(flags=up))

    def scroll(self, amount: int) -> None:
        if amount == 0:
            return
        self._send(self._mouse_input(data=int(amount) * WHEEL_DELTA, flags=MOUSEEVENTF_WHEEL))

    def type_text(self, text: str) -> None:
        if not text:
            return
        if needs_clipboard(text):
            self._set_clipboard_text(text)
            time.sleep(self._paste_delay)
            self.press_keys(["CTRL", "V"])
            return
        batch = []
        for unit in unicode_units(text):
            batch.append(self._key_input(scan=unit, flags=KEYEVENTF_UNICODE))
            batch.append(self._key_input(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            if len(batch) >= 40:
                self._send(*batch)
                batch = []
        if batch:
            self._send(*batch)

    def press_keys(self, keys: Sequence[str]) -> None:
        if not keys:
            return
        names = [str(name).strip().upper() for name in keys]
        for name in names:
            if name not in VK_NAMES:
                raise ValueError("unknown key name: %r" % (name,))
        inputs = [self._key_input(vk=VK_NAMES[name], flags=key_flags(name, up=False)) for name in names]
        inputs += [self._key_input(vk=VK_NAMES[name], flags=key_flags(name, up=True)) for name in reversed(names)]
        self._send(*inputs)

    # -- clipboard -----------------------------------------------------------
    def _set_clipboard_text(self, text: str) -> None:
        user32 = self._user32
        kernel32 = self._kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.restype = ctypes.c_int
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int

        buffer = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(buffer)
        if not user32.OpenClipboard(None):
            raise OSError("OpenClipboard failed")
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not handle:
                raise OSError("GlobalAlloc failed")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise OSError("GlobalLock failed")
            try:
                ctypes.memmove(pointer, ctypes.addressof(buffer), size)
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                raise OSError("SetClipboardData failed")
        finally:
            user32.CloseClipboard()
