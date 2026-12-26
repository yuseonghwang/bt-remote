"""JSON configuration for BT Remote Server.

The config file stores the RFCOMM channel, the optional pairing PIN, the list
of approved Bluetooth devices and default screen snapshot settings. Nothing
leaves the PC — the file is plain local JSON.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

DEFAULTS: Dict[str, Any] = {
    "channel": 3,
    "pair_pin": "",
    "remember_devices": True,
    "allowed_devices": [],
    "screen_max_width": 960,
    "screen_quality": 55,
    "confirm_timeout_seconds": 30,
    "approval_timeout_seconds": 60,
}

CHANNEL_RANGE = (1, 30)
SCREEN_WIDTH_RANGE = (320, 1920)
SCREEN_QUALITY_RANGE = (10, 90)
TIMEOUT_RANGE = (5, 300)


def default_config_path() -> Path:
    """Per-user config location (Windows: %APPDATA%\\BTRemote\\config.json)."""
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / "BTRemote" / "config.json"
    if os.name == "nt":
        return Path.home() / "AppData" / "Roaming" / "BTRemote" / "config.json"
    return Path.home() / ".config" / "btremote" / "config.json"


def normalize_address(address: Any) -> str:
    """Normalise a Bluetooth address to upper-case ``AA:BB:CC:DD:EE:FF``."""
    if not isinstance(address, str):
        return ""
    cleaned = address.strip().upper().replace("-", ":")
    return cleaned


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _sanitize_pin(value: Any) -> str:
    if value is None:
        return ""
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if len(digits) > 8:
        digits = digits[:8]
    if digits and len(digits) < 4:
        return ""
    return digits


def _sanitize_allowed(devices: Any) -> List[Dict[str, str]]:
    result: List[Dict[str, str]] = []
    seen = set()
    if not isinstance(devices, (list, tuple)):
        return result
    for item in devices:
        if isinstance(item, str):
            address, name = normalize_address(item), ""
        elif isinstance(item, dict):
            address = normalize_address(item.get("address"))
            name = item.get("name") if isinstance(item.get("name"), str) else ""
        else:
            continue
        if not address or address in seen:
            continue
        seen.add(address)
        result.append({"address": address, "name": name.strip()[:64]})
    return result


def _sanitize(key: str, value: Any) -> Any:
    if key == "channel":
        return _clamp_int(value, CHANNEL_RANGE[0], CHANNEL_RANGE[1], DEFAULTS["channel"])
    if key == "pair_pin":
        return _sanitize_pin(value)
    if key == "remember_devices":
        return bool(value)
    if key == "allowed_devices":
        return _sanitize_allowed(value)
    if key == "screen_max_width":
        return _clamp_int(value, SCREEN_WIDTH_RANGE[0], SCREEN_WIDTH_RANGE[1], DEFAULTS["screen_max_width"])
    if key == "screen_quality":
        return _clamp_int(value, SCREEN_QUALITY_RANGE[0], SCREEN_QUALITY_RANGE[1], DEFAULTS["screen_quality"])
    if key == "confirm_timeout_seconds":
        return _clamp_int(value, TIMEOUT_RANGE[0], TIMEOUT_RANGE[1], DEFAULTS["confirm_timeout_seconds"])
    if key == "approval_timeout_seconds":
        return _clamp_int(value, TIMEOUT_RANGE[0], TIMEOUT_RANGE[1], DEFAULTS["approval_timeout_seconds"])
    return value


class Config:
    """Thread-safe settings store backed by an optional JSON file."""

    def __init__(self, path: Optional[Union[str, Path]] = None, data: Optional[dict] = None) -> None:
        self.path: Optional[Path] = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULTS)
        if data is not None:
            for key in DEFAULTS:
                if key in data:
                    self._data[key] = _sanitize(key, data[key])
        elif self.path is not None and self.path.exists():
            self._load_file()

    # -- loading / saving ------------------------------------------------
    def _load_file(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))  # type: ignore[union-attr]
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for key in DEFAULTS:
            if key in raw:
                self._data[key] = _sanitize(key, raw[key])

    def save(self) -> bool:
        """Write the config file atomically. Returns False when there is no path."""
        if self.path is None:
            return False
        with self._lock:
            snapshot = copy.deepcopy(self._data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.path)
        return True

    # -- generic access --------------------------------------------------
    def get(self, key: str) -> Any:
        with self._lock:
            return copy.deepcopy(self._data.get(key, DEFAULTS.get(key)))

    def set(self, key: str, value: Any) -> Any:
        if key not in DEFAULTS:
            raise KeyError(key)
        with self._lock:
            self._data[key] = _sanitize(key, value)
            return copy.deepcopy(self._data[key])

    def update(self, values: dict) -> None:
        with self._lock:
            for key, value in values.items():
                if key in DEFAULTS:
                    self._data[key] = _sanitize(key, value)

    def as_dict(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    # -- allowed devices ---------------------------------------------------
    def allowed_devices(self) -> List[Dict[str, str]]:
        with self._lock:
            return copy.deepcopy(self._data["allowed_devices"])

    def is_allowed(self, address: Any) -> bool:
        target = normalize_address(address)
        if not target:
            return False
        with self._lock:
            return any(entry["address"] == target for entry in self._data["allowed_devices"])

    def add_allowed_device(self, address: Any, name: str = "") -> bool:
        target = normalize_address(address)
        if not target:
            return False
        clean_name = (name or "").strip()[:64]
        with self._lock:
            for entry in self._data["allowed_devices"]:
                if entry["address"] == target:
                    if clean_name and not entry["name"]:
                        entry["name"] = clean_name
                    return False
            self._data["allowed_devices"].append({"address": target, "name": clean_name})
            return True

    def remove_allowed_device(self, address: Any) -> bool:
        target = normalize_address(address)
        with self._lock:
            before = len(self._data["allowed_devices"])
            self._data["allowed_devices"] = [
                entry for entry in self._data["allowed_devices"] if entry["address"] != target
            ]
            return len(self._data["allowed_devices"]) < before

    def set_allowed_devices(self, devices: Iterable[Any]) -> None:
        with self._lock:
            self._data["allowed_devices"] = _sanitize_allowed(list(devices))
