"""Command validation and dispatch for BT Remote Server.

The dispatcher is transport independent: it takes one decoded JSON message
plus a :class:`SessionContext` and returns replies. Mouse/keyboard/volume
calls go to an injected backend object, so the full command surface can be
tested on Linux without real Bluetooth, a screen, or Windows APIs.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import protocol
from .power import PowerGuard
from .screen import ScreenCapturer

MAX_MOUSE_DELTA = 1000
MAX_SCROLL_AMOUNT = 20
MAX_TEXT_LENGTH = 2000
MAX_KEYS_PER_COMBO = 4

MODIFIERS = ("CTRL", "ALT", "SHIFT", "WIN")
SPECIAL_KEYS = (
    "ENTER",
    "BACKSPACE",
    "DELETE",
    "TAB",
    "ESC",
    "SPACE",
    "UP",
    "DOWN",
    "LEFT",
    "RIGHT",
    "HOME",
    "END",
    "PAGEUP",
    "PAGEDOWN",
    "PRINTSCREEN",
    "INSERT",
    "CAPSLOCK",
) + tuple("F%d" % n for n in range(1, 13))
LETTER_KEYS = tuple(chr(c) for c in range(ord("A"), ord("Z") + 1))
DIGIT_KEYS = tuple(str(d) for d in range(10))
NAMED_KEYS = frozenset(SPECIAL_KEYS + LETTER_KEYS + DIGIT_KEYS)
MODIFIER_KEYS = frozenset(MODIFIERS)
ALL_KEYS = NAMED_KEYS | MODIFIER_KEYS

SCREEN_WIDTH_REQUEST_RANGE = (160, 4096)
SCREEN_QUALITY_REQUEST_RANGE = (5, 100)
SCREEN_SEQ_RANGE = (0, 2 ** 31 - 1)


class CommandError(Exception):
    """A command failed validation or execution; reported back as ERROR."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@dataclass
class JsonReply:
    message: Dict[str, Any]


@dataclass
class ImageReply:
    meta: Dict[str, Any]
    data: bytes


@dataclass
class CloseReply:
    """Sent as the last reply of a session (``BYE``)."""

    message: Dict[str, Any] = field(default_factory=lambda: {"t": "RESULT", "for": "BYE", "ok": True})


@dataclass
class SessionContext:
    address: str = ""
    device: str = ""
    authenticated: bool = False
    power_guard: PowerGuard = field(default_factory=PowerGuard)


Reply = Any  # JsonReply | ImageReply | CloseReply


# ---------------------------------------------------------------------------
# Field validators (pure functions — unit tested directly)
# ---------------------------------------------------------------------------

def _int_field(msg: dict, key: str, low: int, high: int) -> int:
    value = msg.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CommandError("BAD_FIELD", "%s must be an integer" % key)
    if value < low or value > high:
        raise CommandError("OUT_OF_RANGE", "%s must be between %d and %d" % (key, low, high))
    return value


def _optional_int(msg: dict, key: str, low: int, high: int, default: int) -> int:
    if key not in msg or msg.get(key) is None:
        return default
    return _int_field(msg, key, low, high)


def _choice_field(msg: dict, key: str, choices: Sequence[str]) -> str:
    value = msg.get(key)
    if not isinstance(value, str) or value not in choices:
        raise CommandError("BAD_FIELD", "%s must be one of %s" % (key, ", ".join(choices)))
    return value


def normalize_key_combo(keys: Any) -> List[str]:
    """Validate a key combo such as ``["CTRL", "SHIFT", "ESC"]``.

    Returns the combo with modifiers re-ordered to CTRL, ALT, SHIFT, WIN and
    the final non-modifier key last.
    """
    if not isinstance(keys, (list, tuple)) or not (1 <= len(keys) <= MAX_KEYS_PER_COMBO):
        raise CommandError("BAD_FIELD", "keys must be a list of 1-%d key names" % MAX_KEYS_PER_COMBO)
    normalized: List[str] = []
    for item in keys:
        if not isinstance(item, str):
            raise CommandError("BAD_FIELD", "key names must be strings")
        name = item.strip().upper()
        if name not in ALL_KEYS:
            raise CommandError("UNKNOWN_KEY", "unsupported key: %r" % (item,))
        normalized.append(name)
    modifiers = normalized[:-1]
    main_key = normalized[-1]
    for mod in modifiers:
        if mod not in MODIFIER_KEYS:
            raise CommandError("BAD_FIELD", "only modifiers may come before the final key: %r" % mod)
    if main_key in MODIFIER_KEYS:
        raise CommandError("BAD_FIELD", "shortcut needs a final non-modifier key")
    if len(set(modifiers)) != len(modifiers):
        raise CommandError("BAD_FIELD", "duplicate modifier in shortcut")
    modifiers = sorted(modifiers, key=MODIFIERS.index)
    return modifiers + [main_key]


def validate_text(value: Any) -> str:
    if not isinstance(value, str):
        raise CommandError("BAD_FIELD", "text must be a string")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    if not value:
        raise CommandError("BAD_FIELD", "text must not be empty")
    if len(value) > MAX_TEXT_LENGTH:
        raise CommandError("OUT_OF_RANGE", "text is longer than %d characters" % MAX_TEXT_LENGTH)
    for ch in value:
        code = ord(ch)
        if (code < 0x20 and ch not in "\n\t") or code == 0x7F:
            raise CommandError("BAD_FIELD", "text contains control characters")
    return value


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

class Dispatcher:
    def __init__(
        self,
        backend: Any,
        system: Any,
        screen: Optional[ScreenCapturer] = None,
        *,
        default_width: int = 960,
        default_quality: int = 55,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.backend = backend
        self.system = system
        self.screen = screen
        self.default_width = default_width
        self.default_quality = default_quality
        self._wall_clock = wall_clock
        self._handlers: Dict[str, Callable[[dict, SessionContext], List[Reply]]] = {
            "PING": self._handle_ping,
            "BYE": self._handle_bye,
            "MOUSE_MOVE": self._handle_mouse_move,
            "MOUSE_CLICK": self._handle_mouse_click,
            "MOUSE_DOUBLE": self._handle_mouse_double,
            "MOUSE_SCROLL": self._handle_mouse_scroll,
            "TEXT": self._handle_text,
            "KEY": self._handle_key,
            "VOLUME": self._handle_volume,
            "MEDIA": self._handle_media,
            "POWER_REQ": self._handle_power_request,
            "POWER": self._handle_power,
            "SCREEN": self._handle_screen,
        }

    def handle(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        if not isinstance(msg, dict):
            raise CommandError("BAD_MESSAGE", "message must be an object")
        msg_type = msg.get("t")
        if not isinstance(msg_type, str):
            raise CommandError("BAD_MESSAGE", "message is missing a type")
        if msg_type == "HELLO":
            raise CommandError("UNEXPECTED_COMMAND", "HELLO is handled by the session")
        handler = self._handlers.get(msg_type)
        if handler is None:
            raise CommandError("UNKNOWN_COMMAND", "unknown command: %s" % msg_type)
        if not ctx.authenticated:
            raise CommandError("NOT_AUTHENTICATED", "인증 전에는 명령을 보낼 수 없습니다")
        return handler(msg, ctx)

    # -- helpers -----------------------------------------------------------
    def _backend_call(self, name: str, *args: Any) -> None:
        func = getattr(self.backend, name)
        try:
            func(*args)
        except Exception as exc:  # OS level failure -> report, keep connection
            raise CommandError("ACTION_FAILED", "%s failed: %s" % (name, exc)) from exc

    def _system_call(self, name: str, *args: Any) -> None:
        func = getattr(self.system, name)
        try:
            func(*args)
        except Exception as exc:
            raise CommandError("ACTION_FAILED", "%s failed: %s" % (name, exc)) from exc

    # -- handlers ------------------------------------------------------------
    def _handle_ping(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        return [JsonReply({"t": "PONG", "ts": int(self._wall_clock())})]

    def _handle_bye(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        return [CloseReply()]

    def _handle_mouse_move(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        dx = _int_field(msg, "dx", -MAX_MOUSE_DELTA, MAX_MOUSE_DELTA)
        dy = _int_field(msg, "dy", -MAX_MOUSE_DELTA, MAX_MOUSE_DELTA)
        if dx == 0 and dy == 0:
            return []
        self._backend_call("move_mouse", dx, dy)
        return []

    def _handle_mouse_click(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        button = _choice_field(msg, "button", protocol.BUTTONS)
        self._backend_call("click", button)
        return []

    def _handle_mouse_double(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        button = _choice_field(msg, "button", protocol.BUTTONS)
        self._backend_call("double_click", button)
        return []

    def _handle_mouse_scroll(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        amount = _int_field(msg, "amount", -MAX_SCROLL_AMOUNT, MAX_SCROLL_AMOUNT)
        if amount == 0:
            return []
        self._backend_call("scroll", amount)
        return []

    def _handle_text(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        text = validate_text(msg.get("text"))
        self._backend_call("type_text", text)
        return []

    def _handle_key(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        combo = normalize_key_combo(msg.get("keys"))
        self._backend_call("press_keys", combo)
        return []

    def _handle_volume(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        action = _choice_field(msg, "action", protocol.VOLUME_ACTIONS)
        self._system_call("volume", action)
        return []

    def _handle_media(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        action = _choice_field(msg, "action", protocol.MEDIA_ACTIONS)
        self._system_call("media", action)
        return []

    def _handle_power_request(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        action = _choice_field(msg, "action", protocol.POWER_ACTIONS)
        challenge = ctx.power_guard.request(action)
        return [
            JsonReply(
                {
                    "t": "POWER_CHALLENGE",
                    "action": action,
                    "nonce": challenge["nonce"],
                    "expires_in": challenge["expires_in"],
                }
            )
        ]

    def _handle_power(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        action = _choice_field(msg, "action", protocol.POWER_ACTIONS)
        ok, reason = ctx.power_guard.confirm(action, msg.get("confirm"), msg.get("nonce"))
        if not ok:
            raise CommandError(reason, "전원 명령은 확인 절차를 거쳐야 실행됩니다")
        self._system_call("power", action)
        return [JsonReply({"t": "RESULT", "for": "POWER", "ok": True, "action": action})]

    def _handle_screen(self, msg: dict, ctx: SessionContext) -> List[Reply]:
        if self.screen is None:
            raise CommandError("SCREEN_UNAVAILABLE", "screen capture is not configured")
        seq = _optional_int(msg, "seq", SCREEN_SEQ_RANGE[0], SCREEN_SEQ_RANGE[1], 0)
        width = _optional_int(
            msg, "width", SCREEN_WIDTH_REQUEST_RANGE[0], SCREEN_WIDTH_REQUEST_RANGE[1], self.default_width
        )
        quality = _optional_int(
            msg, "quality", SCREEN_QUALITY_REQUEST_RANGE[0], SCREEN_QUALITY_REQUEST_RANGE[1], self.default_quality
        )
        try:
            meta, jpeg = self.screen.capture(width=width, quality=quality, seq=seq)
        except Exception as exc:
            raise CommandError("SCREEN_FAILED", "화면 캡처 실패: %s" % exc) from exc
        return [ImageReply(meta, jpeg)]
