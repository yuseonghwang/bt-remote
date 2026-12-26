"""System volume, media keys and power control for BT Remote Server.

Volume and media keys use the standard Windows virtual keys (VK_VOLUME_*,
VK_MEDIA_*). Power actions are only ever reached through the Dispatcher after
the two-step PowerGuard confirmation succeeded.
"""
from __future__ import annotations

import abc
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Sequence

# --- virtual keys -------------------------------------------------------------
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3

# Volume up/down move the Windows slider by ~2% per press, so press twice.
VOLUME_STEP_PRESSES = 2

VOLUME_VK: Dict[str, int] = {
    "up": VK_VOLUME_UP,
    "down": VK_VOLUME_DOWN,
    "mute": VK_VOLUME_MUTE,
}
MEDIA_VK: Dict[str, int] = {
    "play_pause": VK_MEDIA_PLAY_PAUSE,
    "next": VK_MEDIA_NEXT_TRACK,
    "prev": VK_MEDIA_PREV_TRACK,
    "stop": VK_MEDIA_STOP,
}
# Power actions that map to the Windows shutdown command. "sleep" has no
# command line and uses powrprof.SetSuspendState instead.
POWER_COMMANDS: Dict[str, List[str]] = {
    "shutdown": ["shutdown", "/s", "/t", "0", "/f"],
    "restart": ["shutdown", "/r", "/t", "0", "/f"],
}
SLEEP_ACTION = "sleep"


def volume_presses(action: str) -> List[int]:
    """Virtual-key presses for a volume action."""
    try:
        vk = VOLUME_VK[action]
    except KeyError:
        raise ValueError("unknown volume action: %r" % (action,))
    if action == "mute":
        return [vk]
    return [vk] * VOLUME_STEP_PRESSES


def media_vk(action: str) -> int:
    try:
        return MEDIA_VK[action]
    except KeyError:
        raise ValueError("unknown media action: %r" % (action,))


def power_command(action: str) -> Optional[List[str]]:
    """Command line for a power action, or ``None`` for sleep (API call)."""
    if action == SLEEP_ACTION:
        return None
    try:
        return list(POWER_COMMANDS[action])
    except KeyError:
        raise ValueError("unknown power action: %r" % (action,))


class SystemControl(abc.ABC):
    @abc.abstractmethod
    def volume(self, action: str) -> None:
        """``up``, ``down`` or ``mute``."""

    @abc.abstractmethod
    def media(self, action: str) -> None:
        """``play_pause``, ``next``, ``prev`` or ``stop``."""

    @abc.abstractmethod
    def power(self, action: str) -> None:
        """``shutdown``, ``restart`` or ``sleep``."""


class WindowsSystemControl(SystemControl):
    KEYEVENTF_KEYUP = 0x0002

    def __init__(self, user32=None, powrprof=None, popen: Optional[Callable[[Sequence[str]], object]] = None) -> None:
        if user32 is None or powrprof is None:
            if sys.platform != "win32":
                raise RuntimeError("WindowsSystemControl can only run on Windows")
            if user32 is None:
                user32 = __import__("ctypes").WinDLL("user32", use_last_error=True)
            if powrprof is None:
                powrprof = __import__("ctypes").WinDLL("powrprof", use_last_error=True)
        self._user32 = user32
        self._powrprof = powrprof
        self._popen = popen or self._default_popen

    @staticmethod
    def _default_popen(command: Sequence[str]):
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen(list(command), creationflags=creationflags, close_fds=True)

    def _press(self, vk: int) -> None:
        self._user32.keybd_event(vk, 0, 0, 0)
        self._user32.keybd_event(vk, 0, self.KEYEVENTF_KEYUP, 0)

    def volume(self, action: str) -> None:
        for vk in volume_presses(action):
            self._press(vk)

    def media(self, action: str) -> None:
        self._press(media_vk(action))

    def power(self, action: str) -> None:
        command = power_command(action)
        if command is None:
            result = self._powrprof.SetSuspendState(0, 1, 0)
            if result == 0:
                raise OSError("SetSuspendState failed")
            return
        self._popen(command)


def create_system_control() -> SystemControl:
    if sys.platform == "win32":
        return WindowsSystemControl()
    raise RuntimeError("BT Remote Server system control is only supported on Windows")
