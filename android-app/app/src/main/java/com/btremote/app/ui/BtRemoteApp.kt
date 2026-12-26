package com.btremote.app.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.btremote.app.BtConnectionManager
import com.btremote.app.ConnectionState
import com.btremote.app.DeviceInfo
import kotlinx.coroutines.launch

private fun requiredBluetoothPermissions(): Array<String> =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        arrayOf(Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BLUETOOTH_SCAN)
    } else {
        arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
    }

private fun hasBluetoothPermissions(context: Context): Boolean =
    requiredBluetoothPermissions().all {
        ContextCompat.checkSelfPermission(context, it) == PackageManager.PERMISSION_GRANTED
    }

@Composable
fun BtRemoteApp() {
    val context = LocalContext.current
    val manager = remember { BtConnectionManager(context.applicationContext) }
    DisposableEffect(Unit) {
        onDispose { manager.close() }
    }

    val state by manager.state.collectAsStateWithLifecycle()
    val devices by manager.devices.collectAsStateWithLifecycle()
    val screenFrame by manager.screen.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    val uiScope = rememberCoroutineScope()

    LaunchedEffect(Unit) {
        manager.messages.collect { message ->
            uiScope.launch {
                snackbarHostState.currentSnackbarData?.dismiss()
                snackbarHostState.showSnackbar(message)
            }
        }
    }

    var hasPermissions by remember { mutableStateOf(hasBluetoothPermissions(context)) }
    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        val granted = hasBluetoothPermissions(context)
        hasPermissions = granted
        if (granted) manager.refreshBonded()
    }
    LaunchedEffect(Unit) {
        if (!hasPermissions) {
            permissionLauncher.launch(requiredBluetoothPermissions())
        } else {
            manager.refreshBonded()
        }
    }

    var tab by rememberSaveable { mutableStateOf(0) }
    var showDeviceDialog by rememberSaveable { mutableStateOf(false) }
    var pin by rememberSaveable { mutableStateOf(manager.pin) }
    var channelText by rememberSaveable { mutableStateOf(manager.channel.toString()) }

    val connected = state is ConnectionState.Connected

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHostState) },
        topBar = {
            ConnectionBar(
                state = state,
                canReconnect = manager.lastAddress != null,
                onPickDevice = {
                    manager.refreshBonded()
                    showDeviceDialog = true
                },
                onReconnect = { manager.reconnect() },
                onDisconnect = { manager.disconnect() },
            )
        },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = tab == 0,
                    onClick = { tab = 0 },
                    icon = { Text("✋") },
                    label = { Text("터치패드") },
                )
                NavigationBarItem(
                    selected = tab == 1,
                    onClick = { tab = 1 },
                    icon = { Text("⌨") },
                    label = { Text("키보드") },
                )
                NavigationBarItem(
                    selected = tab == 2,
                    onClick = { tab = 2 },
                    icon = { Text("🔊") },
                    label = { Text("미디어·전원") },
                )
                NavigationBarItem(
                    selected = tab == 3,
                    onClick = { tab = 3 },
                    icon = { Text("🖥") },
                    label = { Text("화면") },
                )
            }
        },
    ) { padding ->
        Box(
            Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            when (tab) {
                0 -> TouchpadScreen(enabled = connected, manager = manager)
                1 -> KeyboardScreen(enabled = connected, manager = manager)
                2 -> MediaPowerScreen(enabled = connected, manager = manager)
                else -> ScreenViewScreen(enabled = connected, manager = manager, frame = screenFrame)
            }
        }
    }

    if (showDeviceDialog) {
        DeviceDialog(
            devices = devices,
            pin = pin,
            channelText = channelText,
            onPinChange = { value ->
                val digits = value.filter { it.isDigit() }.take(8)
                pin = digits
                manager.pin = digits
            },
            onChannelChange = { value ->
                val digits = value.filter { it.isDigit() }.take(2)
                channelText = digits
                digits.toIntOrNull()?.let { if (it in 1..30) manager.channel = it }
            },
            onDiscover = { manager.startDiscovery() },
            onSelectDevice = { device ->
                showDeviceDialog = false
                manager.stopDiscovery()
                manager.connect(device.address)
            },
            onPairDevice = { device -> manager.pair(device.address) },
            onDismiss = {
                showDeviceDialog = false
                manager.stopDiscovery()
            },
        )
    }
}

@Composable
private fun ConnectionBar(
    state: ConnectionState,
    canReconnect: Boolean,
    onPickDevice: () -> Unit,
    onReconnect: () -> Unit,
    onDisconnect: () -> Unit,
) {
    val title: String
    val subtitle: String
    val dotColor: Color
    when (state) {
        is ConnectionState.Disconnected -> {
            title = "연결 안 됨"
            subtitle = "기기 선택을 눌러 PC를 고르세요"
            dotColor = Color(0xFF94A3B8)
        }
        is ConnectionState.Connecting -> {
            title = "연결 중…"
            subtitle = state.deviceName
            dotColor = Color(0xFFF59E0B)
        }
        is ConnectionState.Authenticating -> {
            title = "인증 중…"
            subtitle = state.note
            dotColor = Color(0xFFF59E0B)
        }
        is ConnectionState.Connected -> {
            title = "연결됨"
            subtitle = "${state.serverName} · ${state.address}"
            dotColor = Color(0xFF16A34A)
        }
        is ConnectionState.Failed -> {
            title = "연결 실패"
            subtitle = state.message
            dotColor = Color(0xFFDC2626)
        }
    }
    Surface(color = MaterialTheme.colorScheme.primaryContainer) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 10.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("●", color = dotColor, fontSize = 16.sp)
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 1)
                    Text(subtitle, style = MaterialTheme.typography.bodySmall, maxLines = 2)
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilledTonalButton(onClick = onPickDevice, modifier = Modifier.weight(1f)) {
                    Text("기기 선택")
                }
                when (state) {
                    is ConnectionState.Connected,
                    is ConnectionState.Connecting,
                    is ConnectionState.Authenticating -> OutlinedButton(onClick = onDisconnect, modifier = Modifier.weight(1f)) {
                        Text("연결 끊기")
                    }
                    else -> Button(onClick = onReconnect, enabled = canReconnect, modifier = Modifier.weight(1f)) {
                        Text("재연결")
                    }
                }
            }
        }
    }
}

@Composable
private fun DeviceDialog(
    devices: List<DeviceInfo>,
    pin: String,
    channelText: String,
    onPinChange: (String) -> Unit,
    onChannelChange: (String) -> Unit,
    onDiscover: () -> Unit,
    onSelectDevice: (DeviceInfo) -> Unit,
    onPairDevice: (DeviceInfo) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("PC 블루투스 기기") },
        text = {
            Column {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = pin,
                        onValueChange = onPinChange,
                        label = { Text("PIN (없으면 비움)") },
                        singleLine = true,
                        modifier = Modifier.weight(1.4f),
                    )
                    OutlinedTextField(
                        value = channelText,
                        onValueChange = onChannelChange,
                        label = { Text("채널") },
                        singleLine = true,
                        modifier = Modifier.weight(0.8f),
                    )
                }
                Spacer(Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("기기 목록", style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
                    TextButton(onClick = onDiscover) { Text("주변 검색") }
                }
                if (devices.isEmpty()) {
                    Text(
                        "페어링된 기기가 없습니다. PC의 블루투스 설정에서 먼저 페어링한 뒤 [주변 검색]을 눌러 주세요.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                } else {
                    LazyColumn(Modifier.heightIn(max = 240.dp)) {
                        items(devices) { device ->
                            DeviceRow(
                                device = device,
                                onClick = {
                                    if (device.bonded) onSelectDevice(device) else onPairDevice(device)
                                },
                            )
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                Text(
                    "처음 연결하면 PC 화면에 [허용] 확인 창이 뜹니다. PC에 PIN을 설정했다면 PIN을 입력하세요.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("닫기") }
        },
    )
}

@Composable
private fun DeviceRow(device: DeviceInfo, onClick: () -> Unit) {
    Surface(
        shape = RoundedCornerShape(10.dp),
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp)
            .clickable(onClick = onClick),
    ) {
        Row(
            Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(device.name, style = MaterialTheme.typography.bodyLarge, maxLines = 1)
                Text(device.address, style = MaterialTheme.typography.bodySmall)
            }
            Text(
                if (device.bonded) "연결" else "페어링",
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge,
            )
        }
    }
}
