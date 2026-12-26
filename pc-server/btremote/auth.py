"""Connection authentication for BT Remote Server.

Rules (checked in this order):

1. Protocol version in ``HELLO`` must match.
2. A device already on the PC's *allowed devices* list is accepted silently.
3. If a pairing PIN is configured on the PC, ``HELLO.pin`` must match it
   (constant-time compare). Wrong or missing PIN is rejected.
4. Without a PIN, unknown devices ask the PC user for approval through the
   ``approve`` callback (the GUI dialog). Headless mode passes ``None`` which
   refuses unknown devices.
"""
from __future__ import annotations

import hmac
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import protocol
from .config import Config, normalize_address

Clock = Callable[[], float]
ApproveCallback = Callable[[str, str], bool]
PendingCallback = Callable[[str, str], None]


@dataclass(frozen=True)
class AuthResult:
    ok: bool
    via: str = ""  # "allowed" | "pin" | "approval"
    reason: str = ""  # machine-readable denial code


class AuthManager:
    def __init__(
        self,
        config: Config,
        approve: Optional[ApproveCallback] = None,
        clock: Clock = time.monotonic,
    ) -> None:
        self.config = config
        self.approve = approve
        self._clock = clock
        self._lock = threading.Lock()

    def authenticate(
        self,
        hello: dict,
        address: str,
        on_pending: Optional[PendingCallback] = None,
    ) -> AuthResult:
        if not isinstance(hello, dict) or hello.get("t") != "HELLO":
            return AuthResult(False, reason="PROTOCOL_ERROR")
        if hello.get("v") != protocol.PROTOCOL_VERSION or isinstance(hello.get("v"), bool):
            return AuthResult(False, reason="VERSION_UNSUPPORTED")

        addr = normalize_address(address)
        if not addr:
            return AuthResult(False, reason="DEVICE_NOT_ALLOWED")

        if self.config.is_allowed(addr):
            return AuthResult(True, via="allowed")

        pin = self.config.get("pair_pin")
        if pin:
            given = hello.get("pin")
            if isinstance(given, str) and hmac.compare_digest(given.strip(), pin):
                self._remember(addr, hello.get("device"))
                return AuthResult(True, via="pin")
            return AuthResult(False, reason="PIN_MISMATCH")

        if self.approve is None:
            return AuthResult(False, reason="DEVICE_NOT_ALLOWED")

        if on_pending is not None:
            try:
                on_pending(addr, _device_name(hello))
            except Exception:
                pass
        try:
            allowed = bool(self.approve(addr, _device_name(hello)))
        except Exception:
            allowed = False
        if not allowed:
            return AuthResult(False, reason="APPROVAL_DENIED")
        self._remember(addr, hello.get("device"))
        return AuthResult(True, via="approval")

    # ------------------------------------------------------------------
    def _remember(self, address: str, device: object) -> None:
        if not self.config.get("remember_devices"):
            return
        name = device if isinstance(device, str) else ""
        with self._lock:
            added = self.config.add_allowed_device(address, name)
            if added:
                try:
                    self.config.save()
                except OSError:
                    pass


def _device_name(hello: dict) -> str:
    device = hello.get("device")
    if isinstance(device, str):
        return device.strip()[:64]
    return ""
