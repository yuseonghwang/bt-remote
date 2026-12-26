"""Two-step guard for power commands (shutdown / restart / sleep).

A phone may not trigger a power action with a single message. It first has to
ask for a challenge (``POWER_REQ`` -> ``POWER_CHALLENGE`` with a one-time
nonce), and then confirm with ``POWER`` containing the nonce and
``"confirm": true``. Each nonce is bound to one action, expires after a short
time and is consumed on use, so a replayed or forged message can never shut
the PC down.
"""
from __future__ import annotations

import secrets
import time
from typing import Callable, Dict, Optional, Tuple

NonceFactory = Callable[[], str]


class PowerGuard:
    def __init__(
        self,
        ttl_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        nonce_factory: Optional[NonceFactory] = None,
        max_pending: int = 4,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._nonce_factory: NonceFactory = nonce_factory or (lambda: secrets.token_hex(12))
        self.max_pending = max(1, int(max_pending))
        self._pending: Dict[str, Dict[str, object]] = {}

    def _purge(self) -> None:
        now = self._clock()
        expired = [nonce for nonce, entry in self._pending.items() if entry["expires"] <= now]
        for nonce in expired:
            del self._pending[nonce]

    def pending_count(self) -> int:
        self._purge()
        return len(self._pending)

    def request(self, action: str) -> Dict[str, object]:
        """Create a one-time challenge for ``action``."""
        self._purge()
        while len(self._pending) >= self.max_pending:
            oldest = min(self._pending, key=lambda n: float(self._pending[n]["expires"]))
            del self._pending[oldest]
        nonce = str(self._nonce_factory())
        while not nonce or nonce in self._pending:
            nonce = str(self._nonce_factory())
        self._pending[nonce] = {"action": action, "expires": self._clock() + self.ttl_seconds}
        return {"nonce": nonce, "expires_in": int(self.ttl_seconds)}

    def confirm(self, action: str, confirm: object, nonce: object) -> Tuple[bool, str]:
        """Verify a ``POWER`` confirmation. Returns ``(ok, error_code)``."""
        if confirm is not True:
            return False, "CONFIRM_REQUIRED"
        self._purge()
        if not isinstance(nonce, str) or not nonce:
            return False, "CHALLENGE_REQUIRED"
        entry = self._pending.get(nonce)
        if entry is None:
            return False, "CHALLENGE_INVALID"
        if entry["action"] != action:
            return False, "CHALLENGE_MISMATCH"
        # Consume the nonce so the same confirmation cannot be replayed.
        del self._pending[nonce]
        return True, ""

    def clear(self) -> None:
        self._pending.clear()
