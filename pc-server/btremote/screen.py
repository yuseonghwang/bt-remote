"""PC screen snapshot capture and JPEG compression.

Bluetooth RFCOMM bandwidth is far too low for smooth live video, so BT Remote
sends on-demand JPEG snapshots: the phone asks for a frame (width + quality),
the PC grabs the primary monitor with ``mss``, resizes it with Pillow and
replies with a compressed JPEG that fits comfortably in one protocol frame.
"""
from __future__ import annotations

import io
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from PIL import Image

from . import protocol

MIN_WIDTH = 320
MAX_WIDTH = 1920
MIN_QUALITY = 10
MAX_QUALITY = 90

Grabber = Callable[[], Image.Image]


def clamp_width(width: Any) -> int:
    try:
        value = int(width)
    except (TypeError, ValueError):
        value = MIN_WIDTH
    return max(MIN_WIDTH, min(MAX_WIDTH, value))


def clamp_quality(quality: Any) -> int:
    try:
        value = int(quality)
    except (TypeError, ValueError):
        value = MIN_QUALITY
    return max(MIN_QUALITY, min(MAX_QUALITY, value))


def fit_width(image: Image.Image, max_width: int) -> Image.Image:
    """Downscale only (never upscale) so the longest side is at most max_width."""
    if image.width <= max_width:
        return image
    ratio = max_width / float(image.width)
    new_height = max(1, int(round(image.height * ratio)))
    return image.resize((max_width, new_height), Image.LANCZOS)


def _jpeg_bytes(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def encode_snapshot(
    image: Image.Image,
    width: int,
    quality: int,
    seq: int = 0,
) -> Tuple[Dict[str, Any], bytes]:
    """Encode a PIL image into a protocol-ready (meta, JPEG) pair.

    * ``width`` is clamped to 320..1920 and ``quality`` to 10..90.
    * If the JPEG would make the protocol frame exceed ``MAX_IMAGE_SIZE`` the
      quality is lowered in steps, then the width is shrunk, until it fits.
    """
    src_w, src_h = image.size
    target_width = clamp_width(width)
    q = clamp_quality(quality)
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    scaled = fit_width(rgb, target_width)

    meta: Dict[str, Any] = {}
    data = b""
    for _ in range(8):
        while True:
            data = _jpeg_bytes(scaled, q)
            meta = {
                "t": "SCREEN",
                "ok": True,
                "seq": int(seq),
                "src_w": int(src_w),
                "src_h": int(src_h),
                "w": int(scaled.width),
                "h": int(scaled.height),
                "quality": int(q),
                "bytes": len(data),
                "ts": int(time.time()),
            }
            if _fits(meta, data) or q <= MIN_QUALITY:
                break
            q = max(MIN_QUALITY, q - 10)
        if _fits(meta, data) or scaled.width <= 160:
            break
        scaled = scaled.resize((max(160, scaled.width * 3 // 4), max(1, scaled.height * 3 // 4)), Image.LANCZOS)
    if not _fits(meta, data):
        raise ValueError("snapshot is too large for a single protocol frame")
    return meta, data


def _fits(meta: Dict[str, Any], jpeg: bytes) -> bool:
    try:
        payload = protocol.encode_image_payload(meta, jpeg)
    except protocol.ProtocolError:
        return False
    return len(payload) <= protocol.MAX_IMAGE_SIZE


class ScreenCapturer:
    """Grabs the primary monitor and returns compressed snapshots."""

    def __init__(
        self,
        grabber: Optional[Grabber] = None,
        default_width: int = 960,
        default_quality: int = 55,
    ) -> None:
        self._grabber = grabber
        self.default_width = clamp_width(default_width)
        self.default_quality = clamp_quality(default_quality)
        self._local = threading.local()

    def _grab(self) -> Image.Image:
        if self._grabber is not None:
            return self._grabber()
        return self._grab_mss()

    def _grab_mss(self) -> Image.Image:
        import mss  # imported lazily so tests and non-capture paths do not need it

        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def capture(
        self,
        width: Optional[int] = None,
        quality: Optional[int] = None,
        seq: int = 0,
    ) -> Tuple[Dict[str, Any], bytes]:
        image = self._grab()
        return encode_snapshot(
            image,
            self.default_width if width is None else width,
            self.default_quality if quality is None else quality,
            seq=seq,
        )

    def close(self) -> None:
        sct = getattr(self._local, "sct", None)
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
            self._local.sct = None
