package com.btremote.app

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.util.UUID

sealed class ConnectionState {
    data object Disconnected : ConnectionState()
    data class Connecting(val deviceName: String) : ConnectionState()
    data class Authenticating(val note: String) : ConnectionState()
    data class Connected(val serverName: String, val address: String) : ConnectionState()
    data class Failed(val message: String) : ConnectionState()
}

data class DeviceInfo(val name: String, val address: String, val bonded: Boolean)

data class ScreenFrame(val bitmap: Bitmap, val meta: JSONObject)

/**
 * Owns the Bluetooth RFCOMM connection to the PC server: bonding/discovery
 * helpers, connect (with a direct-RFCOMM-channel fallback), the HELLO / auth
 * handshake, the ordered command writer and the reader loop that turns
 * incoming frames into state updates.
 */
class BtConnectionManager(context: Context) {
    companion object {
        val SPP_UUID: UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
        const val DEFAULT_CHANNEL = 3
    }

    private enum class AuthOutcome { PENDING, OK, DENIED, OTHER }

    private val appContext = context.applicationContext
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val bluetoothManager = appContext.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
    private val prefs = appContext.getSharedPreferences("btremote", Context.MODE_PRIVATE)

    val adapter: BluetoothAdapter? get() = bluetoothManager?.adapter

    private val _state = MutableStateFlow<ConnectionState>(ConnectionState.Disconnected)
    val state: StateFlow<ConnectionState> = _state

    private val _screen = MutableStateFlow<ScreenFrame?>(null)
    val screen: StateFlow<ScreenFrame?> = _screen

    private val _devices = MutableStateFlow<List<DeviceInfo>>(emptyList())
    val devices: StateFlow<List<DeviceInfo>> = _devices

    private val _messages = MutableSharedFlow<String>(extraBufferCapacity = 16)
    val messages: SharedFlow<String> = _messages

    // Persisted settings shared with the device dialog
    var pin: String
        get() = prefs.getString("pin", "") ?: ""
        set(value) {
            prefs.edit().putString("pin", value.filter { it.isDigit() }.take(8)).apply()
        }

    var channel: Int
        get() = prefs.getInt("channel", DEFAULT_CHANNEL)
        set(value) {
            prefs.edit().putInt("channel", value.coerceIn(1, 30)).apply()
        }

    var lastAddress: String?
        get() = prefs.getString("last_address", null)
        private set(value) {
            prefs.edit().putString("last_address", value).apply()
        }

    // Connection internals
    private var generation = 0
    private var connectJob: Job? = null
    private var writerJob: Job? = null
    private var socket: BluetoothSocket? = null
    private var input: InputStream? = null
    private var output: OutputStream? = null
    private var writeQueue: Channel<JSONObject>? = null
    @Volatile
    private var connected = false
    private var pendingPowerAction: String? = null
    private var screenSeq = 0
    private var lastDeviceName: String = ""
    private var receiverRegistered = false

    private val discoveryReceiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context?, intent: Intent?) {
            when (intent?.action) {
                BluetoothDevice.ACTION_FOUND -> {
                    val device = deviceFromIntent(intent)
                    if (device != null) addFoundDevice(device)
                }
                BluetoothDevice.ACTION_BOND_STATE_CHANGED -> {
                    val device = deviceFromIntent(intent)
                    if (device != null && safeBondState(device) == BluetoothDevice.BOND_BONDED) {
                        refreshBonded()
                        _messages.tryEmit("${safeName(device)} 페어링 완료 — 이제 연결할 수 있어요")
                    }
                }
                BluetoothAdapter.ACTION_DISCOVERY_FINISHED -> {
                    _messages.tryEmit("기기 검색이 끝났습니다")
                }
            }
        }
    }

    init {
        registerDiscoveryReceiver()
        refreshBonded()
    }

    private fun registerDiscoveryReceiver() {
        if (receiverRegistered) return
        try {
            val filter = IntentFilter().apply {
                addAction(BluetoothDevice.ACTION_FOUND)
                addAction(BluetoothDevice.ACTION_BOND_STATE_CHANGED)
                addAction(BluetoothAdapter.ACTION_DISCOVERY_FINISHED)
            }
            ContextCompat.registerReceiver(appContext, discoveryReceiver, filter, ContextCompat.RECEIVER_EXPORTED)
            receiverRegistered = true
        } catch (e: Exception) {
            // Discovery list simply stays limited to bonded devices.
        }
    }

    private fun deviceFromIntent(intent: Intent): BluetoothDevice? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE)
            }
        } catch (e: Exception) {
            null
        }
    }

    // ------------------------------------------------------------ devices
    @SuppressLint("MissingPermission")
    fun safeName(device: BluetoothDevice): String {
        return try {
            device.name ?: device.address
        } catch (e: SecurityException) {
            device.address
        }
    }

    @SuppressLint("MissingPermission")
    fun refreshBonded() {
        val list = ArrayList<DeviceInfo>()
        try {
            val bonded = adapter?.bondedDevices ?: emptySet()
            for (device in bonded) {
                list.add(DeviceInfo(safeName(device), device.address, true))
            }
        } catch (e: SecurityException) {
            // Permission not granted yet; the Activity asks for it first.
        }
        _devices.value = list.sortedBy { it.name.lowercase() }
    }

    /** Reads the bond state without crashing when permission was revoked. */
    @SuppressLint("MissingPermission")
    private fun safeBondState(device: BluetoothDevice): Int = try {
        device.bondState
    } catch (e: SecurityException) {
        BluetoothDevice.BOND_NONE
    }

    private fun addFoundDevice(device: BluetoothDevice) {
        val address = try {
            device.address
        } catch (e: SecurityException) {
            return
        }
        val info = DeviceInfo(safeName(device), address, safeBondState(device) == BluetoothDevice.BOND_BONDED)
        val others = _devices.value.filterNot { it.address == address }
        _devices.value = (others + info).sortedWith(
            compareByDescending<DeviceInfo> { it.bonded }.thenBy { it.name.lowercase() }
        )
    }

    @SuppressLint("MissingPermission")
    fun startDiscovery() {
        try {
            val adapter = adapter
            if (adapter == null) {
                _messages.tryEmit("이 기기에서 블루투스를 사용할 수 없습니다")
                return
            }
            if (adapter.isEnabled) {
                refreshBonded()
                adapter.startDiscovery()
                _messages.tryEmit("주변 기기를 검색하는 중…")
            } else {
                _messages.tryEmit("블루투스가 꺼져 있습니다. 설정에서 블루투스를 켜 주세요")
            }
        } catch (e: SecurityException) {
            _messages.tryEmit("블루투스 권한이 필요합니다")
        }
    }

    @SuppressLint("MissingPermission")
    fun stopDiscovery() {
        try {
            adapter?.cancelDiscovery()
        } catch (e: Exception) {
            // ignore
        }
    }

    @SuppressLint("MissingPermission")
    fun pair(address: String) {
        try {
            val device = adapter?.getRemoteDevice(address)
            if (device == null) {
                _messages.tryEmit("기기를 찾을 수 없습니다")
                return
            }
            if (device.bondState != BluetoothDevice.BOND_BONDED) {
                device.createBond()
                _messages.tryEmit("페어링 창이 뜨면 PC에 표시된 PIN을 확인해 주세요")
            }
        } catch (e: Exception) {
            _messages.tryEmit("페어링을 시작하지 못했습니다: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    // ---------------------------------------------------------- connect
    fun connect(address: String) {
        val device = try {
            adapter?.getRemoteDevice(address)
        } catch (e: Exception) {
            null
        }
        if (device == null) {
            _state.value = ConnectionState.Failed("기기를 찾을 수 없습니다")
            return
        }
        lastAddress = address
        lastDeviceName = safeName(device)
        generation += 1
        val gen = generation
        connectJob?.cancel()
        closeSocket()
        val pinValue = pin
        val channelValue = channel
        connectJob = scope.launch { connectInternal(device, pinValue, channelValue, gen) }
    }

    fun reconnect() {
        val address = lastAddress ?: return
        connect(address)
    }

    fun disconnect() {
        generation += 1
        connectJob?.cancel()
        connected = false
        pendingPowerAction = null
        closeSocket()
        if (_state.value !is ConnectionState.Failed) {
            _state.value = ConnectionState.Disconnected
        }
    }

    /** Call from Activity.onDestroy: stops discovery and closes the socket. */
    fun close() {
        stopDiscovery()
        generation += 1
        connectJob?.cancel()
        closeSocket()
        if (receiverRegistered) {
            try {
                appContext.unregisterReceiver(discoveryReceiver)
            } catch (e: Exception) {
                // ignore
            }
            receiverRegistered = false
        }
        scope.cancel()
    }

    @SuppressLint("MissingPermission")
    private fun openSocket(device: BluetoothDevice, channel: Int): BluetoothSocket {
        var lastError: Exception? = null
        // 1) Direct channel connection: the PC server binds RFCOMM channel N
        //    without registering an SDP record, so SDP-based UUID lookups fail.
        // 2) Insecure SDP lookup (works if the PC exposes the SPP UUID).
        // 3) Secure SDP lookup.
        val attempts: List<() -> BluetoothSocket> = listOf(
            { createChannelSocket(device, channel) },
            { device.createInsecureRfcommSocketToServiceRecord(SPP_UUID) },
            { device.createRfcommSocketToServiceRecord(SPP_UUID) },
        )
        for (attempt in attempts) {
            var candidate: BluetoothSocket? = null
            try {
                candidate = attempt()
                candidate.connect()
                return candidate
            } catch (e: Exception) {
                lastError = e
                closeQuietly(candidate)
            }
        }
        throw IOException(lastError?.message ?: "connection failed", lastError)
    }

    @SuppressLint("MissingPermission")
    private fun createChannelSocket(device: BluetoothDevice, channel: Int): BluetoothSocket {
        val method = device.javaClass.getMethod("createRfcommSocket", Int::class.javaPrimitiveType)
        return method.invoke(device, channel) as BluetoothSocket
    }

    private fun closeQuietly(closeable: Any?) {
        try {
            when (closeable) {
                is BluetoothSocket -> closeable.close()
                is InputStream -> closeable.close()
                is OutputStream -> closeable.close()
                is Channel<*> -> closeable.close()
            }
        } catch (e: Exception) {
            // ignore
        }
    }

    private fun closeSocket() {
        connected = false
        writerJob?.cancel()
        writerJob = null
        closeQuietly(writeQueue)
        writeQueue = null
        closeQuietly(input)
        closeQuietly(output)
        closeQuietly(socket)
        input = null
        output = null
        socket = null
    }

    private fun describeError(e: Exception): String = when (e) {
        is SecurityException -> "블루투스 권한이 없습니다. 권한을 허용해 주세요."
        else -> "연결하지 못했습니다: ${e.message ?: e.javaClass.simpleName}"
    }

    private suspend fun connectInternal(device: BluetoothDevice, pinValue: String, channelValue: Int, gen: Int) {
        _state.value = ConnectionState.Connecting(lastDeviceName)
        try {
            try {
                adapter?.cancelDiscovery()
            } catch (e: SecurityException) {
                // ignore
            }
            val sock = openSocket(device, channelValue)
            if (gen != generation) {
                closeQuietly(sock)
                return
            }
            socket = sock
            val stream = sock.inputStream
            val out = sock.outputStream
            input = stream
            output = out
            _state.value = ConnectionState.Connecting(lastDeviceName)

            val queue = Channel<JSONObject>(Channel.UNLIMITED)
            writeQueue = queue
            writerJob = scope.launch {
                try {
                    for (msg in queue) {
                        out.write(Protocol.encodeJson(msg))
                        out.flush()
                    }
                } catch (e: IOException) {
                    _messages.tryEmit("전송 오류: ${e.message ?: "연결이 끊어졌습니다"}")
                }
            }
            queue.trySend(Commands.hello(Build.MODEL ?: "Android", pinValue))

            val parser = FrameParser()
            val buffer = ByteArray(16 * 1024)
            var authenticated = false
            var denied = false
            while (currentCoroutineContext().isActive && gen == generation) {
                val read = try {
                    stream.read(buffer)
                } catch (e: IOException) {
                    -1
                }
                if (read < 0) break
                val frames = try {
                    parser.feed(buffer.copyOf(read))
                } catch (e: FrameParser.ProtocolException) {
                    _messages.tryEmit("프로토콜 오류: ${e.code}")
                    break
                }
                for (frame in frames) {
                    when (frame) {
                        is FrameParser.Frame.Json -> {
                            when (handleJson(frame.obj)) {
                                AuthOutcome.OK -> authenticated = true
                                AuthOutcome.DENIED -> denied = true
                                else -> {}
                            }
                        }
                        is FrameParser.Frame.Image -> handleImage(frame)
                    }
                }
                if (denied) break
            }

            closeSocket()
            if (gen != generation) return
            when {
                denied -> {
                    // state already holds the failure reason from AUTH_DENIED
                }
                authenticated -> {
                    if (_state.value is ConnectionState.Connected) {
                        _state.value = ConnectionState.Disconnected
                        _messages.tryEmit("PC와의 연결이 끊어졌습니다")
                    }
                }
                _state.value is ConnectionState.Connecting || _state.value is ConnectionState.Authenticating -> {
                    _state.value = ConnectionState.Failed("PC와 연결이 끊어졌습니다")
                }
            }
        } catch (e: Exception) {
            if (gen != generation) return
            closeSocket()
            _state.value = ConnectionState.Failed(describeError(e))
        }
    }

    private fun handleJson(msg: JSONObject): AuthOutcome {
        return when (msg.optString("t")) {
            Protocol.T_AUTH_PENDING -> {
                _state.value = ConnectionState.Authenticating("PC 화면에서 [허용]을 눌러 주세요")
                AuthOutcome.PENDING
            }
            Protocol.T_AUTH_OK -> {
                connected = true
                val serverName = msg.optString("server", "PC")
                val address = lastAddress ?: ""
                _state.value = ConnectionState.Connected(serverName, address)
                _messages.tryEmit("PC에 연결되었습니다")
                AuthOutcome.OK
            }
            Protocol.T_AUTH_DENIED -> {
                val reason = msg.optString("reason")
                val text = when (reason) {
                    "PIN_MISMATCH" -> "PIN이 일치하지 않습니다. 기기 선택 창에서 PIN을 다시 확인해 주세요."
                    "DEVICE_NOT_ALLOWED", "APPROVAL_DENIED" -> "PC에서 이 기기의 연결을 거부했습니다."
                    "VERSION_UNSUPPORTED" -> "앱과 PC 프로그램의 버전이 맞지 않습니다."
                    else -> "연결이 거부되었습니다 ($reason)"
                }
                _messages.tryEmit(text)
                _state.value = ConnectionState.Failed(text)
                AuthOutcome.DENIED
            }
            Protocol.T_POWER_CHALLENGE -> {
                val action = msg.optString("action")
                val nonce = msg.optString("nonce")
                if (action.isNotEmpty() && nonce.isNotEmpty() && pendingPowerAction == action) {
                    pendingPowerAction = null
                    send(Commands.powerConfirm(action, nonce))
                }
                AuthOutcome.OTHER
            }
            Protocol.T_RESULT -> {
                if (msg.optString("for") == "POWER") {
                    _messages.tryEmit("전원 명령을 보냈습니다")
                }
                AuthOutcome.OTHER
            }
            Protocol.T_ERROR -> {
                _messages.tryEmit("PC 오류: ${msg.optString("code")} ${msg.optString("message")}")
                AuthOutcome.OTHER
            }
            Protocol.T_PONG -> AuthOutcome.OTHER
            else -> AuthOutcome.OTHER
        }
    }

    private fun handleImage(frame: FrameParser.Frame.Image) {
        try {
            val bitmap = BitmapFactory.decodeByteArray(frame.jpeg, 0, frame.jpeg.size)
            if (bitmap != null) {
                _screen.value = ScreenFrame(bitmap, frame.meta)
            }
        } catch (e: OutOfMemoryError) {
            _messages.tryEmit("화면 이미지가 너무 커서 표시할 수 없습니다")
        }
    }

    // ------------------------------------------------------------- send
    fun send(obj: JSONObject): Boolean {
        if (!connected) return false
        val queue = writeQueue ?: return false
        return queue.trySend(obj).isSuccess
    }

    fun sendClick(button: String = "left") {
        send(Commands.click(button))
    }

    fun sendDoubleClick(button: String = "left") {
        send(Commands.doubleClick(button))
    }

    fun sendMove(dx: Int, dy: Int) {
        if (dx == 0 && dy == 0) return
        val clampedX = dx.coerceIn(-Protocol.MAX_MOUSE_DELTA, Protocol.MAX_MOUSE_DELTA)
        val clampedY = dy.coerceIn(-Protocol.MAX_MOUSE_DELTA, Protocol.MAX_MOUSE_DELTA)
        send(Commands.mouseMove(clampedX, clampedY))
    }

    fun sendScroll(amount: Int) {
        val clamped = amount.coerceIn(-Protocol.MAX_SCROLL_AMOUNT, Protocol.MAX_SCROLL_AMOUNT)
        if (clamped == 0) return
        send(Commands.scroll(clamped))
    }

    fun sendText(text: String) {
        val trimmed = text.take(Protocol.MAX_TEXT_LENGTH)
        if (trimmed.isEmpty()) return
        send(Commands.text(trimmed))
    }

    fun sendKeys(vararg keys: String) {
        if (keys.isEmpty()) return
        send(Commands.keys(keys.toList()))
    }

    fun sendVolume(action: String) {
        send(Commands.volume(action))
    }

    fun sendMedia(action: String) {
        send(Commands.media(action))
    }

    /** Asks the PC for a confirmation nonce; the actual POWER message follows on challenge. */
    fun requestPower(action: String) {
        pendingPowerAction = action
        if (!send(Commands.powerRequest(action))) {
            pendingPowerAction = null
        }
    }

    fun requestScreen(width: Int, quality: Int) {
        screenSeq += 1
        send(Commands.screenRequest(screenSeq, width.coerceIn(160, 4096), quality.coerceIn(5, 100)))
    }
}
