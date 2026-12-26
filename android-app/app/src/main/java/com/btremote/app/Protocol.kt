package com.btremote.app

import org.json.JSONArray
import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.StandardCharsets

/**
 * BT Remote wire protocol (Android side).
 *
 * Frame layout (big-endian):
 *   'B' 'R' | type (1 byte) | payload length (4 bytes) | payload
 *
 * type 'J' (0x4A): UTF-8 JSON object (commands and replies)
 * type 'I' (0x49): screen snapshot = meta length (4 bytes) + meta JSON + JPEG
 *
 * Mirrors pc-server/btremote/protocol.py; the Python test-suite cross-checks
 * these constants.
 */
object Protocol {
    const val VERSION = 1
    val MAGIC = byteArrayOf(0x42, 0x52) // "BR"
    const val FRAME_JSON = 0x4A // 'J'
    const val FRAME_IMAGE = 0x49 // 'I'
    const val MAX_JSON_SIZE = 65_536
    const val MAX_IMAGE_SIZE = 4_194_304
    const val MAX_IMAGE_META_SIZE = 16_384

    // Client -> server commands
    const val T_HELLO = "HELLO"
    const val T_PING = "PING"
    const val T_BYE = "BYE"
    const val T_MOUSE_MOVE = "MOUSE_MOVE"
    const val T_MOUSE_CLICK = "MOUSE_CLICK"
    const val T_MOUSE_DOUBLE = "MOUSE_DOUBLE"
    const val T_MOUSE_SCROLL = "MOUSE_SCROLL"
    const val T_TEXT = "TEXT"
    const val T_KEY = "KEY"
    const val T_VOLUME = "VOLUME"
    const val T_MEDIA = "MEDIA"
    const val T_POWER_REQ = "POWER_REQ"
    const val T_POWER = "POWER"
    const val T_SCREEN = "SCREEN"

    // Server -> client replies / events
    const val T_AUTH_OK = "AUTH_OK"
    const val T_AUTH_DENIED = "AUTH_DENIED"
    const val T_AUTH_PENDING = "AUTH_PENDING"
    const val T_POWER_CHALLENGE = "POWER_CHALLENGE"
    const val T_RESULT = "RESULT"
    const val T_ERROR = "ERROR"
    const val T_PONG = "PONG"

    // Must match the server-side validation limits
    const val MAX_MOUSE_DELTA = 1000
    const val MAX_SCROLL_AMOUNT = 20
    const val MAX_TEXT_LENGTH = 2000

    // Mouse button names accepted by MOUSE_CLICK / MOUSE_DOUBLE
    val BUTTONS = listOf("left", "right", "middle")

    // Action names accepted by VOLUME / MEDIA / POWER_REQ / POWER
    val VOLUME_ACTIONS = listOf("up", "down", "mute")
    val MEDIA_ACTIONS = listOf("play_pause", "next", "prev", "stop")
    val POWER_ACTIONS = listOf("shutdown", "restart", "sleep")

    fun encodeFrame(type: Int, payload: ByteArray): ByteArray {
        val out = ByteArray(7 + payload.size)
        out[0] = MAGIC[0]
        out[1] = MAGIC[1]
        out[2] = type.toByte()
        val length = payload.size
        out[3] = (length ushr 24).toByte()
        out[4] = (length ushr 16).toByte()
        out[5] = (length ushr 8).toByte()
        out[6] = length.toByte()
        System.arraycopy(payload, 0, out, 7, payload.size)
        return out
    }

    fun encodeJson(obj: JSONObject): ByteArray {
        val payload = obj.toString().toByteArray(StandardCharsets.UTF_8)
        require(payload.size <= MAX_JSON_SIZE) { "JSON frame is too large" }
        return encodeFrame(FRAME_JSON, payload)
    }

    fun encodeImagePayload(meta: JSONObject, jpeg: ByteArray): ByteArray {
        val metaBytes = meta.toString().toByteArray(StandardCharsets.UTF_8)
        val out = ByteArray(4 + metaBytes.size + jpeg.size)
        ByteBuffer.wrap(out, 0, 4).order(ByteOrder.BIG_ENDIAN).putInt(metaBytes.size)
        System.arraycopy(metaBytes, 0, out, 4, metaBytes.size)
        System.arraycopy(jpeg, 0, out, 4 + metaBytes.size, jpeg.size)
        return out
    }

    fun encodeImageFrame(meta: JSONObject, jpeg: ByteArray): ByteArray =
        encodeFrame(FRAME_IMAGE, encodeImagePayload(meta, jpeg))
}

/** Incremental frame parser for the client side of the RFCOMM stream. */
class FrameParser(
    private val maxJsonSize: Int = Protocol.MAX_JSON_SIZE,
    private val maxImageSize: Int = Protocol.MAX_IMAGE_SIZE,
) {
    sealed class Frame {
        data class Json(val obj: JSONObject) : Frame()
        data class Image(val meta: JSONObject, val jpeg: ByteArray) : Frame()
    }

    class ProtocolException(val code: String, message: String) : Exception(message)

    private var buffer = ByteArray(0)

    fun feed(data: ByteArray): List<Frame> {
        if (data.isEmpty()) return emptyList()
        buffer = buffer + data
        val frames = ArrayList<Frame>()
        while (true) {
            val frame = parseOne() ?: break
            frames.add(frame)
        }
        return frames
    }

    private fun parseOne(): Frame? {
        if (buffer.size < 3) return null
        if (buffer[0] != Protocol.MAGIC[0] || buffer[1] != Protocol.MAGIC[1]) {
            buffer = ByteArray(0)
            throw ProtocolException("BAD_MAGIC", "frame does not start with BR")
        }
        val type = buffer[2].toInt() and 0xFF
        val limit = when (type) {
            Protocol.FRAME_JSON -> maxJsonSize
            Protocol.FRAME_IMAGE -> maxImageSize
            else -> {
                buffer = ByteArray(0)
                throw ProtocolException("BAD_FRAME_TYPE", "unknown frame type $type")
            }
        }
        if (buffer.size < 7) return null
        val length = readIntBigEndian(buffer, 3)
        if (length < 0 || length > limit) {
            buffer = ByteArray(0)
            throw ProtocolException("FRAME_TOO_LARGE", "frame length $length exceeds limit $limit")
        }
        if (buffer.size < 7 + length) return null
        val payload = buffer.copyOfRange(7, 7 + length)
        buffer = buffer.copyOfRange(7 + length, buffer.size)
        return decodePayload(type, payload)
    }

    private fun decodePayload(type: Int, payload: ByteArray): Frame {
        if (type == Protocol.FRAME_JSON) {
            if (payload.size > maxJsonSize) throw ProtocolException("FRAME_TOO_LARGE", "JSON frame too large")
            val obj = try {
                JSONObject(String(payload, StandardCharsets.UTF_8))
            } catch (e: Exception) {
                throw ProtocolException("BAD_JSON", "invalid JSON message")
            }
            if (obj.optString("t").isEmpty()) throw ProtocolException("BAD_MESSAGE", "message is missing a type")
            return Frame.Json(obj)
        }
        if (payload.size < 4) throw ProtocolException("BAD_IMAGE", "image payload is too short")
        val metaLen = readIntBigEndian(payload, 0)
        if (metaLen <= 0 || metaLen > Protocol.MAX_IMAGE_META_SIZE || 4 + metaLen > payload.size) {
            throw ProtocolException("BAD_IMAGE", "invalid image meta length")
        }
        val meta = try {
            JSONObject(String(payload, 4, metaLen, StandardCharsets.UTF_8))
        } catch (e: Exception) {
            throw ProtocolException("BAD_IMAGE", "invalid image meta JSON")
        }
        if (meta.optString("t").isEmpty()) throw ProtocolException("BAD_IMAGE", "image meta is missing a type")
        val jpeg = payload.copyOfRange(4 + metaLen, payload.size)
        if (jpeg.isEmpty()) throw ProtocolException("BAD_IMAGE", "image payload has no JPEG data")
        return Frame.Image(meta, jpeg)
    }

    private fun readIntBigEndian(data: ByteArray, offset: Int): Int {
        return ((data[offset].toInt() and 0xFF) shl 24) or
            ((data[offset + 1].toInt() and 0xFF) shl 16) or
            ((data[offset + 2].toInt() and 0xFF) shl 8) or
            (data[offset + 3].toInt() and 0xFF)
    }
}

/** Builders for every command the phone sends to the PC server. */
object Commands {
    fun hello(deviceName: String, pin: String): JSONObject = JSONObject()
        .put("t", Protocol.T_HELLO)
        .put("v", Protocol.VERSION)
        .put("device", deviceName)
        .put("pin", pin)

    fun ping(): JSONObject = JSONObject().put("t", Protocol.T_PING)

    fun bye(): JSONObject = JSONObject().put("t", Protocol.T_BYE)

    fun mouseMove(dx: Int, dy: Int): JSONObject = JSONObject()
        .put("t", Protocol.T_MOUSE_MOVE)
        .put("dx", dx)
        .put("dy", dy)

    fun click(button: String): JSONObject = JSONObject()
        .put("t", Protocol.T_MOUSE_CLICK)
        .put("button", button)

    fun doubleClick(button: String): JSONObject = JSONObject()
        .put("t", Protocol.T_MOUSE_DOUBLE)
        .put("button", button)

    fun scroll(amount: Int): JSONObject = JSONObject()
        .put("t", Protocol.T_MOUSE_SCROLL)
        .put("amount", amount)

    fun text(text: String): JSONObject = JSONObject()
        .put("t", Protocol.T_TEXT)
        .put("text", text)

    fun keys(keys: List<String>): JSONObject = JSONObject()
        .put("t", Protocol.T_KEY)
        .put("keys", JSONArray(keys))

    fun volume(action: String): JSONObject = JSONObject()
        .put("t", Protocol.T_VOLUME)
        .put("action", action)

    fun media(action: String): JSONObject = JSONObject()
        .put("t", Protocol.T_MEDIA)
        .put("action", action)

    fun powerRequest(action: String): JSONObject = JSONObject()
        .put("t", Protocol.T_POWER_REQ)
        .put("action", action)

    /** Final confirmation; the server only executes it with confirm=true + a valid nonce. */
    fun powerConfirm(action: String, nonce: String): JSONObject = JSONObject()
        .put("t", Protocol.T_POWER)
        .put("action", action)
        .put("confirm", true)
        .put("nonce", nonce)

    fun screenRequest(seq: Int, width: Int, quality: Int): JSONObject = JSONObject()
        .put("t", Protocol.T_SCREEN)
        .put("seq", seq)
        .put("width", width)
        .put("quality", quality)
}
