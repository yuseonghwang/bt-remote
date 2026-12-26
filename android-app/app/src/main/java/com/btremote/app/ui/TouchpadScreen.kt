package com.btremote.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.btremote.app.BtConnectionManager

@Composable
fun TouchpadScreen(enabled: Boolean, manager: BtConnectionManager) {
    Column(
        Modifier
            .fillMaxSize()
            .padding(12.dp)
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .weight(1f)
        ) {
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .clip(RoundedCornerShape(16.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant)
                    .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(16.dp))
                    .pointerInput(enabled) {
                        if (!enabled) return@pointerInput
                        detectTapGestures(
                            onTap = { manager.sendClick("left") },
                            onDoubleTap = { manager.sendDoubleClick("left") },
                            onLongPress = { manager.sendClick("right") },
                        )
                    }
                    .pointerInput(enabled) {
                        if (!enabled) return@pointerInput
                        var accX = 0f
                        var accY = 0f
                        detectDragGestures { change, dragAmount ->
                            change.consume()
                            accX += dragAmount.x
                            accY += dragAmount.y
                            val dx = accX.toInt()
                            val dy = accY.toInt()
                            if (dx != 0 || dy != 0) {
                                accX -= dx
                                accY -= dy
                                manager.sendMove(dx, dy)
                            }
                        }
                    },
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("터치패드", style = MaterialTheme.typography.headlineSmall)
                    Spacer(Modifier.height(8.dp))
                    Text(
                        "끌기 = 마우스 이동\n탭 = 왼쪽 클릭\n두 번 탭 = 더블클릭\n길게 누르기 = 오른쪽 클릭",
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (!enabled) {
                        Spacer(Modifier.height(12.dp))
                        Text(
                            "PC에 연결되면 사용할 수 있습니다",
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                }
            }
            Spacer(Modifier.width(8.dp))
            ScrollStrip(
                enabled = enabled,
                manager = manager,
                modifier = Modifier
                    .width(64.dp)
                    .fillMaxHeight(),
            )
        }
        Spacer(Modifier.height(10.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = { manager.sendClick("left") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(58.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("왼쪽 클릭", maxLines = 1)
            }
            Button(
                onClick = { manager.sendClick("right") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(58.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("오른쪽 클릭", maxLines = 1)
            }
            Button(
                onClick = { manager.sendDoubleClick("left") },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(58.dp),
                contentPadding = PaddingValues(4.dp),
            ) {
                Text("더블클릭", maxLines = 1)
            }
        }
    }
}

@Composable
private fun ScrollStrip(enabled: Boolean, manager: BtConnectionManager, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(16.dp))
            .background(MaterialTheme.colorScheme.secondaryContainer)
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(52.dp)
                .clickable(enabled = enabled) { manager.sendScroll(3) },
            contentAlignment = Alignment.Center,
        ) {
            Text("▲ 위로", style = MaterialTheme.typography.labelMedium)
        }
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .pointerInput(enabled) {
                    if (!enabled) return@pointerInput
                    var acc = 0f
                    detectDragGestures { change, dragAmount ->
                        change.consume()
                        acc += dragAmount.y
                        val steps = (acc / 24f).toInt()
                        if (steps != 0) {
                            acc -= steps * 24f
                            manager.sendScroll(-steps)
                        }
                    }
                },
            contentAlignment = Alignment.Center,
        ) {
            Text(
                "끌어서\n스크롤",
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.labelLarge,
            )
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(52.dp)
                .clickable(enabled = enabled) { manager.sendScroll(-3) },
            contentAlignment = Alignment.Center,
        ) {
            Text("▼ 아래로", style = MaterialTheme.typography.labelMedium)
        }
    }
}
