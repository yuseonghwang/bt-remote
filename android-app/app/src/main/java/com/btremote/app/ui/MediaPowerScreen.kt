package com.btremote.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.btremote.app.BtConnectionManager

@Composable
fun MediaPowerScreen(enabled: Boolean, manager: BtConnectionManager) {
    var confirmAction by remember { mutableStateOf<String?>(null) }

    Column(
        Modifier
            .fillMaxSize()
            .padding(12.dp)
            .verticalScroll(rememberScrollState())
    ) {
        Text("소리", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = { manager.sendVolume("down") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("볼륨 －")
            }
            Button(
                onClick = { manager.sendVolume("mute") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("음소거")
            }
            Button(
                onClick = { manager.sendVolume("up") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("볼륨 ＋")
            }
        }

        Spacer(Modifier.height(18.dp))
        Text("미디어", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FilledTonalButton(
                onClick = { manager.sendMedia("prev") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("◀◀ 이전")
            }
            FilledTonalButton(
                onClick = { manager.sendMedia("play_pause") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("▶ / ⏸")
            }
            FilledTonalButton(
                onClick = { manager.sendMedia("next") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(64.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("다음 ▶▶")
            }
        }

        Spacer(Modifier.height(18.dp))
        Text("PC 전원", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        Text(
            "버튼을 누르면 확인 창이 먼저 뜨고, 확인을 누른 뒤에만 실행돼요.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(8.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            OutlinedButton(
                onClick = { confirmAction = "sleep" },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(60.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("절전")
            }
            OutlinedButton(
                onClick = { confirmAction = "restart" },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(60.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("다시 시작")
            }
            Button(
                onClick = { confirmAction = "shutdown" },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(60.dp),
                contentPadding = PaddingValues(4.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.error,
                    contentColor = MaterialTheme.colorScheme.onError,
                ),
            ) {
                Text("종료")
            }
        }

        if (!enabled) {
            Spacer(Modifier.height(16.dp))
            Text(
                "PC에 연결되면 볼륨·미디어·전원 버튼을 사용할 수 있습니다.",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }

    confirmAction?.let { action ->
        val title = when (action) {
            "shutdown" -> "PC를 종료할까요?"
            "restart" -> "PC를 다시 시작할까요?"
            else -> "PC를 절전 모드로 전환할까요?"
        }
        val body = when (action) {
            "shutdown" -> "확인을 누르면 PC가 종료됩니다. 저장하지 않은 작업이 있으면 먼저 저장하세요."
            "restart" -> "확인을 누르면 PC가 다시 시작됩니다. 저장하지 않은 작업이 있으면 먼저 저장하세요."
            else -> "확인을 누르면 PC가 절전 모드로 들어갑니다."
        }
        AlertDialog(
            onDismissRequest = { confirmAction = null },
            title = { Text(title) },
            text = { Text(body) },
            confirmButton = {
                Button(onClick = {
                    manager.requestPower(action)
                    confirmAction = null
                }) {
                    Text("확인")
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmAction = null }) {
                    Text("취소")
                }
            },
        )
    }
}
