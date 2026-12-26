package com.btremote.app

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** JVM unit tests for the pure-Kotlin protocol layer (no Android APIs). */
class ProtocolTest {

    @Test
    fun encodeJsonFrameHasHeaderAndPayload() {
        val frame = Protocol.encodeJson(Commands.mouseMove(10, -5))
        assertEquals('B'.code.toByte(), frame[0])
        assertEquals('R'.code.toByte(), frame[1])
        assertEquals('J'.code.toByte(), frame[2])
        val length = ((frame[3].toInt() and 0xFF) shl 24) or
            ((frame[4].toInt() and 0xFF) shl 16) or
            ((frame[5].toInt() and 0xFF) shl 8) or
            (frame[6].toInt() and 0xFF)
        assertEquals((frame.size - 7).toLong(), length.toLong())
        val obj = JSONObject(String(frame, 7, length, Charsets.UTF_8))
        assertEquals("MOUSE_MOVE", obj.getString("t"))
        assertEquals(10, obj.getInt("dx"))
        assertEquals(-5, obj.getInt("dy"))
    }

    @Test
    fun parserHandlesFragmentedJsonFrames() {
        val parser = FrameParser()
        val first = Protocol.encodeJson(Commands.click("left"))
        val second = Protocol.encodeJson(Commands.scroll(-2))
        val all = first + second

        val frames = ArrayList<FrameParser.Frame>()
        frames += parser.feed(all.copyOfRange(0, 3))
        frames += parser.feed(all.copyOfRange(3, first.size + 2))
        frames += parser.feed(all.copyOfRange(first.size + 2, all.size))

        assertEquals(2, frames.size)
        val firstJson = frames[0] as FrameParser.Frame.Json
        assertEquals("MOUSE_CLICK", firstJson.obj.getString("t"))
        assertEquals("left", firstJson.obj.getString("button"))
        val secondJson = frames[1] as FrameParser.Frame.Json
        assertEquals("MOUSE_SCROLL", secondJson.obj.getString("t"))
        assertEquals(-2, secondJson.obj.getInt("amount"))
    }

    @Test
    fun parserDecodesImageFrames() {
        val meta = JSONObject().put("t", "SCREEN").put("w", 640).put("h", 360).put("quality", 55)
        val jpeg = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0x01, 0x02, 0xFF.toByte(), 0xD9.toByte())
        val frame = Protocol.encodeImageFrame(meta, jpeg)

        val frames = FrameParser().feed(frame)
        assertEquals(1, frames.size)
        val image = frames[0] as FrameParser.Frame.Image
        assertEquals(640, image.meta.getInt("w"))
        assertEquals(360, image.meta.getInt("h"))
        assertEquals("SCREEN", image.meta.getString("t"))
        assertArrayEquals(jpeg, image.jpeg)
    }

    @Test
    fun parserMixedJsonAndImageAndTrailingBytes() {
        val parser = FrameParser()
        val json = Protocol.encodeJson(Commands.ping())
        val image = Protocol.encodeImageFrame(JSONObject().put("t", "SCREEN").put("seq", 3), byteArrayOf(1, 2, 3))
        val stream = json + image + json.copyOfRange(0, 4)

        val firstBatch = parser.feed(stream)
        assertEquals(2, firstBatch.size)
        assertTrue(firstBatch[0] is FrameParser.Frame.Json)
        assertTrue(firstBatch[1] is FrameParser.Frame.Image)

        val secondBatch = parser.feed(json.copyOfRange(4, json.size))
        assertEquals(1, secondBatch.size)
        assertEquals("PING", (secondBatch[0] as FrameParser.Frame.Json).obj.getString("t"))
    }

    @Test
    fun parserRejectsBadMagic() {
        val parser = FrameParser()
        try {
            parser.feed(byteArrayOf(0x00, 0x01, 0x02))
            fail("expected ProtocolException")
        } catch (e: FrameParser.ProtocolException) {
            assertEquals("BAD_MAGIC", e.code)
        }
    }

    @Test
    fun parserRejectsOversizedFrameBeforePayloadArrives() {
        val parser = FrameParser(maxJsonSize = 16)
        val header = byteArrayOf(
            'B'.code.toByte(), 'R'.code.toByte(), 'J'.code.toByte(),
            0x00, 0x00, 0x00, 0x11,
        )
        try {
            parser.feed(header)
            fail("expected ProtocolException")
        } catch (e: FrameParser.ProtocolException) {
            assertEquals("FRAME_TOO_LARGE", e.code)
        }
    }

    @Test
    fun parserRejectsInvalidJson() {
        val payload = "{not json".toByteArray(Charsets.UTF_8)
        val frame = Protocol.encodeFrame(Protocol.FRAME_JSON, payload)
        try {
            FrameParser().feed(frame)
            fail("expected ProtocolException")
        } catch (e: FrameParser.ProtocolException) {
            assertEquals("BAD_JSON", e.code)
        }
    }

    @Test
    fun parserRejectsBrokenImagePayload() {
        val frame = Protocol.encodeFrame(Protocol.FRAME_IMAGE, byteArrayOf(0, 0, 0, 50, 1, 2))
        try {
            FrameParser().feed(frame)
            fail("expected ProtocolException")
        } catch (e: FrameParser.ProtocolException) {
            assertEquals("BAD_IMAGE", e.code)
        }
    }

    @Test
    fun helloCarriesVersionDeviceAndPin() {
        val hello = Commands.hello("Pixel 9", "123456")
        assertEquals("HELLO", hello.getString("t"))
        assertEquals(Protocol.VERSION, hello.getInt("v"))
        assertEquals("Pixel 9", hello.getString("device"))
        assertEquals("123456", hello.getString("pin"))
    }

    @Test
    fun powerConfirmAlwaysCarriesConfirmFlag() {
        val obj = Commands.powerConfirm("shutdown", "abc123")
        assertEquals("POWER", obj.getString("t"))
        assertTrue(obj.getBoolean("confirm"))
        assertEquals("shutdown", obj.getString("action"))
        assertEquals("abc123", obj.getString("nonce"))
    }

    @Test
    fun keyComboSerialisesAsJsonArray() {
        val obj = Commands.keys(listOf("CTRL", "SHIFT", "ESC"))
        assertEquals("KEY", obj.getString("t"))
        val array = obj.getJSONArray("keys")
        assertEquals(3, array.length())
        assertEquals("CTRL", array.getString(0))
        assertEquals("SHIFT", array.getString(1))
        assertEquals("ESC", array.getString(2))
    }

    @Test
    fun screenRequestCarriesSeqWidthQuality() {
        val obj = Commands.screenRequest(7, 960, 55)
        assertEquals("SCREEN", obj.getString("t"))
        assertEquals(7, obj.getInt("seq"))
        assertEquals(960, obj.getInt("width"))
        assertEquals(55, obj.getInt("quality"))
    }

    @Test
    fun volumeMediaPowerRequestsUseServerActionNames() {
        assertEquals("VOLUME", Commands.volume("mute").getString("t"))
        assertEquals("mute", Commands.volume("mute").getString("action"))
        assertEquals("MEDIA", Commands.media("play_pause").getString("t"))
        assertEquals("POWER_REQ", Commands.powerRequest("sleep").getString("t"))
        assertEquals("sleep", Commands.powerRequest("sleep").getString("action"))
    }

    @Test
    fun jsonFrameTooLargeIsRejected() {
        val big = JSONObject().put("t", "TEXT").put("text", "a".repeat(Protocol.MAX_JSON_SIZE))
        try {
            Protocol.encodeJson(big)
            fail("expected IllegalArgumentException")
        } catch (e: IllegalArgumentException) {
            // expected
        }
    }
}
