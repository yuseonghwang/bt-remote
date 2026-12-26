import json
import socket
import struct
import unittest

from helpers import make_dispatcher  # noqa: F401  (sets sys.path)
from btremote import protocol
from btremote.protocol import FrameReader, ProtocolError


class ScriptedRecv:
    """recv() double that yields scripted chunks (or raises socket.timeout)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def __call__(self, n):
        self.calls += 1
        if not self.script:
            return b""
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if len(item) > n:
            self.script.insert(0, item[n:])
            return item[:n]
        return item


class EncodeFrameTests(unittest.TestCase):
    def test_json_frame_header_layout(self):
        frame = protocol.encode_json({"t": "PING"})
        self.assertEqual(frame[0:2], b"BR")
        self.assertEqual(frame[2:3], b"J")
        (length,) = struct.unpack(">I", frame[3:7])
        self.assertEqual(length, len(frame) - 7)
        self.assertEqual(json.loads(frame[7:].decode("utf-8")), {"t": "PING"})

    def test_unicode_json_roundtrip(self):
        payload = {"t": "TEXT", "text": "안녕하세요 반갑습니다 😀"}
        frame = protocol.encode_json(payload)
        reader = FrameReader(ScriptedRecv([frame]))
        frame_type, data = reader.read_frame()
        self.assertEqual(frame_type, protocol.FRAME_JSON)
        self.assertEqual(protocol.decode_json(data), payload)

    def test_json_size_limit_enforced_on_encode(self):
        big = {"t": "TEXT", "text": "a" * protocol.MAX_JSON_SIZE}
        with self.assertRaises(ProtocolError) as ctx:
            protocol.encode_json(big)
        self.assertEqual(ctx.exception.code, "FRAME_TOO_LARGE")

    def test_unknown_frame_type_rejected_on_encode(self):
        with self.assertRaises(ValueError):
            protocol.encode_frame(b"X", b"data")

    def test_decode_json_rejects_malformed(self):
        with self.assertRaises(ProtocolError) as ctx:
            protocol.decode_json(b"not json")
        self.assertEqual(ctx.exception.code, "BAD_JSON")
        with self.assertRaises(ProtocolError) as ctx:
            protocol.decode_json(b"[1,2,3]")
        self.assertEqual(ctx.exception.code, "BAD_JSON")
        with self.assertRaises(ProtocolError) as ctx:
            protocol.decode_json(b'{"x":1}')
        self.assertEqual(ctx.exception.code, "BAD_MESSAGE")
        with self.assertRaises(ProtocolError) as ctx:
            protocol.decode_json(b"\xff\xfe")
        self.assertEqual(ctx.exception.code, "BAD_JSON")


class FrameReaderTests(unittest.TestCase):
    def test_reads_multiple_frames_in_one_chunk(self):
        data = protocol.encode_json({"t": "PING"}) + protocol.encode_json({"t": "BYE"})
        reader = FrameReader(ScriptedRecv([data]))
        first = reader.read_frame()
        second = reader.read_frame()
        self.assertEqual(protocol.decode_json(first[1])["t"], "PING")
        self.assertEqual(protocol.decode_json(second[1])["t"], "BYE")
        self.assertIsNone(reader.read_frame())

    def test_handles_byte_by_byte_fragmentation(self):
        frame = protocol.encode_json({"t": "MOUSE_MOVE", "dx": 3, "dy": -4})
        chunks = [frame[i:i + 1] for i in range(len(frame))]
        reader = FrameReader(ScriptedRecv(chunks))
        frame_type, payload = reader.read_frame()
        self.assertEqual(frame_type, protocol.FRAME_JSON)
        self.assertEqual(protocol.decode_json(payload), {"t": "MOUSE_MOVE", "dx": 3, "dy": -4})

    def test_timeout_keeps_partial_buffer(self):
        frame = protocol.encode_json({"t": "PING"})
        script = [frame[:4], socket.timeout("poll"), frame[4:9], socket.timeout("poll"), frame[9:]]
        reader = FrameReader(ScriptedRecv(script))
        with self.assertRaises(socket.timeout):
            reader.read_frame()
        self.assertEqual(reader.buffered_bytes, 4)
        with self.assertRaises(socket.timeout):
            reader.read_frame()
        frame_type, payload = reader.read_frame()
        self.assertEqual(protocol.decode_json(payload)["t"], "PING")

    def test_clean_eof_returns_none(self):
        reader = FrameReader(ScriptedRecv([]))
        self.assertIsNone(reader.read_frame())

    def test_truncated_frame_raises(self):
        frame = protocol.encode_json({"t": "PING"})
        reader = FrameReader(ScriptedRecv([frame[:6]]))
        with self.assertRaises(ProtocolError) as ctx:
            reader.read_frame()
        self.assertEqual(ctx.exception.code, "TRUNCATED_FRAME")

    def test_bad_magic_raises(self):
        reader = FrameReader(ScriptedRecv([b"XXJ\x00\x00\x00\x02{}"]))
        with self.assertRaises(ProtocolError) as ctx:
            reader.read_frame()
        self.assertEqual(ctx.exception.code, "BAD_MAGIC")

    def test_bad_frame_type_raises(self):
        reader = FrameReader(ScriptedRecv([b"BRZ\x00\x00\x00\x00"]))
        with self.assertRaises(ProtocolError) as ctx:
            reader.read_frame()
        self.assertEqual(ctx.exception.code, "BAD_FRAME_TYPE")

    def test_oversized_length_rejected_before_payload_arrives(self):
        header = b"BRJ" + struct.pack(">I", protocol.MAX_JSON_SIZE + 1)
        reader = FrameReader(ScriptedRecv([header]))
        with self.assertRaises(ProtocolError) as ctx:
            reader.read_frame()
        self.assertEqual(ctx.exception.code, "FRAME_TOO_LARGE")

    def test_custom_limits_respected(self):
        frame = protocol.encode_json({"t": "PING"})
        reader = FrameReader(ScriptedRecv([frame]), max_json_size=4)
        with self.assertRaises(ProtocolError) as ctx:
            reader.read_frame()
        self.assertEqual(ctx.exception.code, "FRAME_TOO_LARGE")


class ImageFrameTests(unittest.TestCase):
    def test_image_frame_roundtrip(self):
        meta = {"t": "SCREEN", "w": 640, "h": 360, "quality": 55, "bytes": 4}
        jpeg = b"\xff\xd8\x01\x02\xff\xd9"
        frame = protocol.encode_image_frame(meta, jpeg)
        self.assertEqual(frame[0:3], b"BRI")
        reader = FrameReader(ScriptedRecv([frame]))
        frame_type, payload = reader.read_frame()
        self.assertEqual(frame_type, protocol.FRAME_IMAGE)
        parsed_meta, parsed_jpeg = protocol.parse_image_payload(payload)
        self.assertEqual(parsed_meta, meta)
        self.assertEqual(parsed_jpeg, jpeg)

    def test_image_payload_too_short(self):
        with self.assertRaises(ProtocolError) as ctx:
            protocol.parse_image_payload(b"\x00\x01")
        self.assertEqual(ctx.exception.code, "BAD_IMAGE")

    def test_image_payload_bad_meta_length(self):
        payload = struct.pack(">I", 500) + b"{}" + b"\xff\xd8"
        with self.assertRaises(ProtocolError) as ctx:
            protocol.parse_image_payload(payload)
        self.assertEqual(ctx.exception.code, "BAD_IMAGE")

    def test_image_payload_missing_jpeg(self):
        meta = json.dumps({"t": "SCREEN"}).encode("utf-8")
        payload = struct.pack(">I", len(meta)) + meta
        with self.assertRaises(ProtocolError) as ctx:
            protocol.parse_image_payload(payload)
        self.assertEqual(ctx.exception.code, "BAD_IMAGE")

    def test_read_json_message_rejects_image_frame(self):
        frame = (protocol.FRAME_IMAGE, b"1234")
        with self.assertRaises(ProtocolError) as ctx:
            protocol.read_json_message(frame)
        self.assertEqual(ctx.exception.code, "UNEXPECTED_FRAME")


if __name__ == "__main__":
    unittest.main()
