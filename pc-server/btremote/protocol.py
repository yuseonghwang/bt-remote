"""BT Remote wire protocol (PC server side).

Every frame on the RFCOMM stream has the same fixed header::

    +------+------+------+-----------------+------------------+
    | 'B'  | 'R'  | type | length (4B BE)  | payload (length) |
    +------+------+------+-----------------+------------------+

* type ``'J'`` (0x4A): UTF-8 JSON object, used for commands and replies.
* type ``'I'`` (0x49): screen snapshot payload = meta length (4 B BE)
  + UTF-8 JSON meta + JPEG bytes.

The Android client implements the same layout in
``android-app/app/src/main/java/com/btremote/app/Protocol.kt``; the Python
test-suite checks that both sides agree on the constants and command names.
"""
from __future__ import annotations

import json
import struct
from typing import Any, Callable, Optional, Tuple

PROTOCOL_VERSION = 1
MAGIC = b"BR"
FRAME_JSON = b"J"
FRAME_IMAGE = b"I"
HEADER_SIZE = 7  # MAGIC(2) + type(1) + length(4)
LENGTH_SIZE = 4
MAX_JSON_SIZE = 64 * 1024
MAX_IMAGE_SIZE = 4 * 1024 * 1024
MAX_IMAGE_META_SIZE = 16 * 1024

BUTTONS = ("left", "right", "middle")
POWER_ACTIONS = ("shutdown", "restart", "sleep")
VOLUME_ACTIONS = ("up", "down", "mute")
MEDIA_ACTIONS = ("play_pause", "next", "prev", "stop")

# Commands sent by the phone (client -> server).
CLIENT_COMMANDS = (
    "HELLO",
    "PING",
    "BYE",
    "MOUSE_MOVE",
    "MOUSE_CLICK",
    "MOUSE_DOUBLE",
    "MOUSE_SCROLL",
    "TEXT",
    "KEY",
    "VOLUME",
    "MEDIA",
    "POWER_REQ",
    "POWER",
    "SCREEN",
)
# Messages sent by the PC (server -> client). "SCREEN" also appears here as the
# meta "t" of the image frame reply.
SERVER_MESSAGES = (
    "AUTH_OK",
    "AUTH_DENIED",
    "AUTH_PENDING",
    "POWER_CHALLENGE",
    "RESULT",
    "ERROR",
    "PONG",
    "SCREEN",
)
KNOWN_COMMANDS = frozenset(CLIENT_COMMANDS)


class ProtocolError(Exception):
    """Raised when bytes on the wire do not follow the BT Remote framing."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------

def encode_frame(frame_type: bytes, payload: bytes) -> bytes:
    if frame_type not in (FRAME_JSON, FRAME_IMAGE):
        raise ValueError("unknown frame type: %r" % (frame_type,))
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload must be bytes")
    limit = MAX_JSON_SIZE if frame_type == FRAME_JSON else MAX_IMAGE_SIZE
    if len(payload) > limit:
        raise ProtocolError("FRAME_TOO_LARGE", "frame payload exceeds %d bytes" % limit)
    return MAGIC + frame_type + struct.pack(">I", len(payload)) + bytes(payload)


def encode_json(obj: dict) -> bytes:
    """Encode a JSON message dict into a complete ``J`` frame."""
    if not isinstance(obj, dict):
        raise TypeError("JSON message must be a dict")
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return encode_frame(FRAME_JSON, payload)


def decode_json(payload: bytes) -> dict:
    """Decode a JSON ``J`` frame payload and check the envelope."""
    try:
        obj = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("BAD_JSON", str(exc)) from exc
    if not isinstance(obj, dict):
        raise ProtocolError("BAD_JSON", "message must be a JSON object")
    msg_type = obj.get("t")
    if not isinstance(msg_type, str) or not msg_type:
        raise ProtocolError("BAD_MESSAGE", "message is missing a type")
    return obj


def encode_image_payload(meta: dict, jpeg: bytes) -> bytes:
    """Build the payload of an ``I`` frame: meta length + meta JSON + JPEG."""
    meta_bytes = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(meta_bytes) > MAX_IMAGE_META_SIZE:
        raise ProtocolError("FRAME_TOO_LARGE", "image meta JSON is too large")
    if not isinstance(jpeg, (bytes, bytearray)) or not jpeg:
        raise ValueError("jpeg data must be non-empty bytes")
    return struct.pack(">I", len(meta_bytes)) + meta_bytes + bytes(jpeg)


def encode_image_frame(meta: dict, jpeg: bytes) -> bytes:
    payload = encode_image_payload(meta, jpeg)
    return encode_frame(FRAME_IMAGE, payload)


def parse_image_payload(payload: bytes) -> Tuple[dict, bytes]:
    """Split an ``I`` frame payload into (meta dict, JPEG bytes)."""
    if len(payload) < LENGTH_SIZE:
        raise ProtocolError("BAD_IMAGE", "image payload is too short")
    (meta_len,) = struct.unpack(">I", payload[:LENGTH_SIZE])
    if meta_len == 0 or meta_len > MAX_IMAGE_META_SIZE or LENGTH_SIZE + meta_len > len(payload):
        raise ProtocolError("BAD_IMAGE", "invalid image meta length")
    try:
        meta = json.loads(payload[LENGTH_SIZE:LENGTH_SIZE + meta_len].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("BAD_IMAGE", "invalid image meta JSON: %s" % exc) from exc
    if not isinstance(meta, dict) or not isinstance(meta.get("t"), str):
        raise ProtocolError("BAD_IMAGE", "image meta must be a JSON object with a type")
    jpeg = bytes(payload[LENGTH_SIZE + meta_len:])
    if not jpeg:
        raise ProtocolError("BAD_IMAGE", "image payload has no JPEG data")
    return meta, jpeg


# ---------------------------------------------------------------------------
# Stream reader
# ---------------------------------------------------------------------------

class FrameReader:
    """Incremental frame parser around a ``recv(n) -> bytes`` callable.

    Partial reads are buffered, so a socket timeout raised between chunks is
    safe: the next call to :meth:`read_frame` continues where it left off.
    """

    def __init__(
        self,
        recv: Callable[[int], bytes],
        max_json_size: int = MAX_JSON_SIZE,
        max_image_size: int = MAX_IMAGE_SIZE,
    ) -> None:
        self._recv = recv
        self.max_json_size = max_json_size
        self.max_image_size = max_image_size
        self._buffer = bytearray()

    @property
    def buffered_bytes(self) -> int:
        return len(self._buffer)

    def feed(self, data: bytes) -> None:
        """Add already-received bytes to the internal buffer."""
        if data:
            self._buffer.extend(data)

    def try_parse(self) -> Optional[Tuple[bytes, bytes]]:
        """Return one complete ``(frame_type, payload)`` if available."""
        buf = self._buffer
        if len(buf) < 3:
            return None
        magic = bytes(buf[0:2])
        frame_type = bytes(buf[2:3])
        if magic != MAGIC:
            self._buffer.clear()
            raise ProtocolError("BAD_MAGIC", "frame does not start with BR")
        if frame_type == FRAME_JSON:
            limit = self.max_json_size
        elif frame_type == FRAME_IMAGE:
            limit = self.max_image_size
        else:
            self._buffer.clear()
            raise ProtocolError("BAD_FRAME_TYPE", "unknown frame type 0x%02X" % frame_type[0])
        if len(buf) < HEADER_SIZE:
            return None
        (length,) = struct.unpack(">I", bytes(buf[3:7]))
        if length > limit:
            self._buffer.clear()
            raise ProtocolError("FRAME_TOO_LARGE", "frame length %d exceeds limit %d" % (length, limit))
        total = HEADER_SIZE + length
        if len(buf) < total:
            return None
        payload = bytes(buf[HEADER_SIZE:total])
        del self._buffer[:total]
        return frame_type, payload

    def read_frame(self) -> Optional[Tuple[bytes, bytes]]:
        """Read until one full frame is available.

        Returns ``None`` on a clean end of stream (peer closed between
        frames). Any socket timeout raised by ``recv`` propagates to the caller
        while the partial buffer is kept.
        """
        while True:
            frame = self.try_parse()
            if frame is not None:
                return frame
            chunk = self._recv(4096)
            if not chunk:
                if self._buffer:
                    raise ProtocolError("TRUNCATED_FRAME", "connection closed in the middle of a frame")
                return None
            self._buffer.extend(chunk)


def read_json_message(frame: Tuple[bytes, bytes]) -> dict:
    """Decode a client frame that must be a JSON message."""
    frame_type, payload = frame
    if frame_type != FRAME_JSON:
        raise ProtocolError("UNEXPECTED_FRAME", "client may only send JSON frames")
    return decode_json(payload)


def describe_frame(frame: Optional[Tuple[bytes, bytes]]) -> str:
    if frame is None:
        return "EOF"
    frame_type, payload = frame
    return "%s frame (%d bytes)" % (frame_type.decode("ascii", "replace"), len(payload))
