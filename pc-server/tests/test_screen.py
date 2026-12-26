import io
import random
import unittest
from unittest import mock

from helpers import make_dispatcher  # noqa: F401  (sets sys.path)
from PIL import Image

from btremote import protocol
from btremote.screen import (
    MAX_QUALITY,
    MAX_WIDTH,
    MIN_QUALITY,
    MIN_WIDTH,
    ScreenCapturer,
    clamp_quality,
    clamp_width,
    encode_snapshot,
    fit_width,
)


def gradient_image(width, height):
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            pixels[x, y] = ((x * 255) // max(1, width - 1), (y * 255) // max(1, height - 1), (x + y) % 256)
    return image


def noise_image(width, height, seed=7):
    rng = random.Random(seed)
    data = bytes(rng.randrange(256) for _ in range(width * height * 3))
    return Image.frombytes("RGB", (width, height), data)


class ClampTests(unittest.TestCase):
    def test_width_clamp(self):
        self.assertEqual(clamp_width(10), MIN_WIDTH)
        self.assertEqual(clamp_width(5000), MAX_WIDTH)
        self.assertEqual(clamp_width(800), 800)
        self.assertEqual(clamp_width("700"), 700)
        self.assertEqual(clamp_width("abc"), MIN_WIDTH)

    def test_quality_clamp(self):
        self.assertEqual(clamp_quality(1), MIN_QUALITY)
        self.assertEqual(clamp_quality(500), MAX_QUALITY)
        self.assertEqual(clamp_quality(55), 55)
        self.assertEqual(clamp_quality(None), MIN_QUALITY)

    def test_fit_width_never_upscales(self):
        small = Image.new("RGB", (200, 100))
        self.assertEqual(fit_width(small, 960).size, (200, 100))
        big = Image.new("RGB", (1600, 900))
        self.assertEqual(fit_width(big, 800).size, (800, 450))


class EncodeSnapshotTests(unittest.TestCase):
    def test_resizes_and_compresses_to_jpeg(self):
        image = gradient_image(1920, 1080)
        meta, jpeg = encode_snapshot(image, 640, 60, seq=5)
        self.assertEqual(meta["t"], "SCREEN")
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["seq"], 5)
        self.assertEqual(meta["src_w"], 1920)
        self.assertEqual(meta["src_h"], 1080)
        self.assertEqual(meta["w"], 640)
        self.assertEqual(meta["h"], 360)
        self.assertEqual(meta["quality"], 60)
        self.assertEqual(meta["bytes"], len(jpeg))
        self.assertEqual(jpeg[:2], b"\xff\xd8")
        self.assertEqual(jpeg[-2:], b"\xff\xd9")
        decoded = Image.open(io.BytesIO(jpeg))
        self.assertEqual(decoded.format, "JPEG")
        self.assertEqual(decoded.size, (640, 360))

    def test_quality_and_width_are_clamped(self):
        image = gradient_image(800, 600)
        meta, _ = encode_snapshot(image, 100, 3)
        self.assertEqual(meta["w"], MIN_WIDTH)
        self.assertEqual(meta["quality"], MIN_QUALITY)
        meta, _ = encode_snapshot(image, 99999, 500)
        self.assertEqual(meta["w"], 800, "must not upscale past the source width")
        self.assertEqual(meta["quality"], MAX_QUALITY)

    def test_lower_quality_gives_smaller_jpeg(self):
        image = noise_image(640, 360)
        _, high = encode_snapshot(image, 640, 90)
        _, low = encode_snapshot(image, 640, 20)
        self.assertLess(len(low), len(high))

    def test_converted_to_rgb_for_palette_images(self):
        palette = gradient_image(400, 200).convert("P")
        meta, jpeg = encode_snapshot(palette, 400, 50)
        self.assertEqual(Image.open(io.BytesIO(jpeg)).mode, "RGB")
        self.assertEqual(meta["w"], 400)

    def test_frame_roundtrip_through_protocol(self):
        meta, jpeg = encode_snapshot(gradient_image(640, 480), 480, 55, seq=11)
        frame = protocol.encode_image_frame(meta, jpeg)
        reader = protocol.FrameReader(lambda n: b"")
        reader.feed(frame)
        frame_type, payload = reader.try_parse()
        self.assertEqual(frame_type, protocol.FRAME_IMAGE)
        parsed_meta, parsed_jpeg = protocol.parse_image_payload(payload)
        self.assertEqual(parsed_meta, meta)
        self.assertEqual(parsed_jpeg, jpeg)
        self.assertLessEqual(len(frame) - 7, protocol.MAX_IMAGE_SIZE)

    def test_oversized_frame_falls_back_to_lower_quality_then_width(self):
        image = noise_image(1280, 720)
        with mock.patch.object(protocol, "MAX_IMAGE_SIZE", 60_000):
            meta, jpeg = encode_snapshot(image, 1280, 90, seq=2)
            payload = protocol.encode_image_payload(meta, jpeg)
            self.assertLessEqual(len(payload), 60_000)
            self.assertEqual(meta["bytes"], len(jpeg))
            self.assertTrue(meta["quality"] < 90 or meta["w"] < 1280)

    def test_impossible_limit_raises(self):
        image = noise_image(640, 480)
        with mock.patch.object(protocol, "MAX_IMAGE_SIZE", 120):
            with self.assertRaises(ValueError):
                encode_snapshot(image, 640, 90)


class ScreenCapturerTests(unittest.TestCase):
    def test_uses_grabber_and_defaults(self):
        calls = []

        def grabber():
            calls.append(1)
            return Image.new("RGB", (1000, 500), (10, 20, 30))

        capturer = ScreenCapturer(grabber=grabber, default_width=500, default_quality=45)
        meta, jpeg = capturer.capture(seq=9)
        self.assertEqual(len(calls), 1)
        self.assertEqual(meta["w"], 500)
        self.assertEqual(meta["h"], 250)
        self.assertEqual(meta["quality"], 45)
        self.assertEqual(meta["seq"], 9)
        self.assertTrue(jpeg)

    def test_explicit_overrides(self):
        capturer = ScreenCapturer(grabber=lambda: Image.new("RGB", (1000, 500)), default_width=500, default_quality=45)
        meta, _ = capturer.capture(width=400, quality=80, seq=1)
        self.assertEqual(meta["w"], 400)
        self.assertEqual(meta["quality"], 80)

    def test_defaults_are_clamped(self):
        capturer = ScreenCapturer(grabber=lambda: Image.new("RGB", (3000, 1000)), default_width=9999, default_quality=1)
        self.assertEqual(capturer.default_width, MAX_WIDTH)
        self.assertEqual(capturer.default_quality, MIN_QUALITY)

    def test_capture_failure_propagates(self):
        def grabber():
            raise OSError("no display")

        capturer = ScreenCapturer(grabber=grabber)
        with self.assertRaises(OSError):
            capturer.capture()

    def test_dispatcher_uses_capturer(self):
        capturer = ScreenCapturer(grabber=lambda: Image.new("RGB", (800, 600)), default_width=400, default_quality=50)
        dispatcher, _, _ = make_dispatcher(screen=capturer)
        from helpers import make_ctx

        reply = dispatcher.handle({"t": "SCREEN", "seq": 4, "width": 320, "quality": 30}, make_ctx())[0]
        self.assertEqual(reply.meta["w"], 320)
        self.assertEqual(reply.meta["h"], 240)
        self.assertEqual(reply.meta["quality"], 30)
        self.assertEqual(reply.meta["seq"], 4)
        self.assertEqual(reply.meta["bytes"], len(reply.data))


if __name__ == "__main__":
    unittest.main()
