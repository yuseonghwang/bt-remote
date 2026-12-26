"""Shared fakes for the BT Remote Server test-suite (runs on Linux)."""
from __future__ import annotations

import pathlib
import sys
import time
from typing import Any, Callable, List, Optional, Tuple

PC_SERVER_DIR = pathlib.Path(__file__).resolve().parents[1]
PROJECT_DIR = PC_SERVER_DIR.parent
if str(PC_SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PC_SERVER_DIR))

from btremote.actions import Dispatcher, SessionContext  # noqa: E402
from btremote.power import PowerGuard  # noqa: E402


class FakeBackend:
    def __init__(self) -> None:
        self.calls: List[Tuple[Any, ...]] = []
        self.fail: Optional[str] = None

    def _record(self, name: str, *args: Any) -> None:
        if self.fail is not None:
            raise RuntimeError(self.fail)
        self.calls.append((name,) + args)

    def move_mouse(self, dx: int, dy: int) -> None:
        self._record("move_mouse", dx, dy)

    def click(self, button: str) -> None:
        self._record("click", button)

    def double_click(self, button: str) -> None:
        self._record("double_click", button)

    def scroll(self, amount: int) -> None:
        self._record("scroll", amount)

    def type_text(self, text: str) -> None:
        self._record("type_text", text)

    def press_keys(self, keys) -> None:
        self._record("press_keys", list(keys))


class FakeSystem:
    def __init__(self) -> None:
        self.calls: List[Tuple[Any, ...]] = []
        self.fail: Optional[str] = None

    def _record(self, name: str, *args: Any) -> None:
        if self.fail is not None:
            raise RuntimeError(self.fail)
        self.calls.append((name,) + args)

    def volume(self, action: str) -> None:
        self._record("volume", action)

    def media(self, action: str) -> None:
        self._record("media", action)

    def power(self, action: str) -> None:
        self._record("power", action)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


def make_ctx(
    authenticated: bool = True,
    ttl: float = 30.0,
    clock: Optional[Callable[[], float]] = None,
    nonce_factory: Optional[Callable[[], str]] = None,
) -> SessionContext:
    guard = PowerGuard(
        ttl_seconds=ttl,
        clock=clock or time.monotonic,
        nonce_factory=nonce_factory,
    )
    return SessionContext(
        address="AA:BB:CC:DD:EE:FF",
        device="TestPhone",
        authenticated=authenticated,
        power_guard=guard,
    )


def make_dispatcher(screen: Any = None, backend: Any = None, system: Any = None):
    backend = backend if backend is not None else FakeBackend()
    system = system if system is not None else FakeSystem()
    dispatcher = Dispatcher(
        backend,
        system,
        screen,
        default_width=960,
        default_quality=55,
        wall_clock=lambda: 1700000000.0,
    )
    return dispatcher, backend, system


class ScriptedSocket:
    """Minimal socket double for Session tests using two real socketpairs."""

    @staticmethod
    def pair():
        import socket

        return socket.socketpair()
