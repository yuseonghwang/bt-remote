"""Abstract mouse/keyboard backend and platform selection."""
from __future__ import annotations

import abc
import sys
from typing import Sequence


class InputBackend(abc.ABC):
    """Executes mouse and keyboard actions on the PC."""

    @abc.abstractmethod
    def move_mouse(self, dx: int, dy: int) -> None:
        """Move the cursor by (dx, dy) pixels relative to its position."""

    @abc.abstractmethod
    def click(self, button: str) -> None:
        """Click ``left``, ``right`` or ``middle`` once."""

    @abc.abstractmethod
    def double_click(self, button: str) -> None:
        """Double-click ``left``, ``right`` or ``middle``."""

    @abc.abstractmethod
    def scroll(self, amount: int) -> None:
        """Scroll the wheel; positive = up, negative = down (one notch = 1)."""

    @abc.abstractmethod
    def type_text(self, text: str) -> None:
        """Type text; Korean / non-ASCII text is pasted through the clipboard."""

    @abc.abstractmethod
    def press_keys(self, keys: Sequence[str]) -> None:
        """Press a key combo such as ``["CTRL", "C"]`` or ``["ENTER"]``."""


def needs_clipboard(text: str) -> bool:
    """True when text cannot be typed with Unicode key events alone.

    Windows ``KEYEVENTF_UNICODE`` injects any UTF-16 character directly, but
    newlines/tabs would not act as Enter/Tab, and some apps ignore Unicode
    injection for Hangul. Routing those through clipboard + Ctrl+V works in
    every Windows text field.
    """
    return any(ord(ch) < 0x20 or ord(ch) > 0x7E for ch in text)


def create_backend() -> InputBackend:
    """Create the backend for the current OS (Windows only)."""
    if sys.platform == "win32":
        from .windows_input import WindowsInputBackend

        return WindowsInputBackend()
    raise RuntimeError("BT Remote Server input backend is only supported on Windows")
