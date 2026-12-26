package com.btremote.app.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.btremote.app.BtConnectionManager
import com.btremote.app.ScreenFrame
import kotlinx.coroutines.delay

@Composable
fun ScreenViewScreen(enabled: Boolean, manager: BtConnectionManager, frame: ScreenFrame?) {
    var autoRefresh by rememberSaveable { mutableStateOf(false) }
    var zoom by rememberSaveable { mutableStateOf(1f) }
    var offsetX by remember { mutableStateOf(0f) }
    var offsetY by remember { mutableStateOf(0f) }
    var qualityMode by rememberSaveable { mutableStateOf(1) }

    // preset = Triple(width, jpegQuality, label)
    val presets = listOf(
        Triple(640, 45, "절약"),
        Triple(960, 60, "보통"),
        Triple(1280, 75, "선명"),
    )

    LaunchedEffect(autoRefresh, enabled) {
        if (autoRefresh && enabled) {
            while (true) {
                val preset = presets[qualityMode]
                manager.requestScreen(preset.first, preset.second)
                delay(1000L)
            }
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .padding(12.dp)
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = {
                    val preset = presets[qualityMode]
                    manager.requestScreen(preset.first, preset.second)
                },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(52.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("스냅샷 새로고침")
            }
            Text("1초 자동", style = MaterialTheme.typography.labelLarge)
            Switch(
                checked = autoRefresh,
                onCheckedChange = { autoRefresh = it },
                enabled = enabled,
            )
        }
        Spacer(Modifier.height(6.dp))
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text("화질", style = MaterialTheme.typography.labelLarge)
            presets.forEachIndexed { index, preset ->
                FilterChip(
                    selected = qualityMode == index,
                    onClick = { qualityMode = index },
                    label = { Text(preset.third) },
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            OutlinedButton(
                onClick = {
                    zoom = (zoom - 0.25f).coerceAtLeast(1f)
                    if (zoom <= 1f) {
                        offsetX = 0f
                        offsetY = 0f
                    }
                },
                enabled = frame != null,
                contentPadding = PaddingValues(horizontal = 14.dp),
            ) {
                Text("－")
            }
            Text(
                "${(zoom * 100).toInt()}%",
                modifier = Modifier.width(56.dp),
                textAlign = TextAlign.Center,
            )
            OutlinedButton(
                onClick = { zoom = (zoom + 0.25f).coerceAtMost(4f) },
                enabled = frame != null,
                contentPadding = PaddingValues(horizontal = 14.dp),
            ) {
                Text("＋")
            }
            Text(
                "확대 후 화면을 끌어서 이동",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Spacer(Modifier.height(6.dp))
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(Color.Black)
                .clipToBounds()
                .pointerInput(zoom) {
                    if (zoom <= 1f) return@pointerInput
                    detectDragGestures { change, dragAmount ->
                        change.consume()
                        val limit = 500f * (zoom - 1f)
                        offsetX = (offsetX + dragAmount.x).coerceIn(-limit, limit)
                        offsetY = (offsetY + dragAmount.y).coerceIn(-limit, limit)
                    }
                },
            contentAlignment = Alignment.Center,
        ) {
            if (frame != null) {
                Image(
                    bitmap = frame.bitmap.asImageBitmap(),
                    contentDescription = "PC 화면 스냅샷",
                    contentScale = ContentScale.Fit,
                    modifier = Modifier
                        .fillMaxSize()
                        .graphicsLayer {
                            scaleX = zoom
                            scaleY = zoom
                            translationX = offsetX
                            translationY = offsetY
                        },
                )
            } else {
                Text(
                    if (enabled) {
                        "[스냅샷 새로고침]을 누르면 PC 화면을 가져옵니다.\n" +
                            "블루투스 속도 때문에 실시간 영상 대신 가벼운 스냅샷(최대 1초에 1장)만 보여 줘요."
                    } else {
                        "PC에 연결되면 화면 스냅샷을 볼 수 있습니다."
                    },
                    color = Color.White,
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(20.dp),
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        if (frame != null) {
            Text(
                "${frame.meta.optInt("w")}×${frame.meta.optInt("h")} · ${frame.meta.optInt("bytes") / 1024}KB · 품질 ${frame.meta.optInt("quality")}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
