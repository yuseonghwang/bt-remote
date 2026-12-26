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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import com.btremote.app.BtConnectionManager

@Composable
fun KeyboardScreen(enabled: Boolean, manager: BtConnectionManager) {
    var text by rememberSaveable { mutableStateOf("") }
    val sendCurrentText = {
        if (text.isNotEmpty() && enabled) {
            manager.sendText(text)
            text = ""
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .padding(12.dp)
            .verticalScroll(rememberScrollState())
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = text,
                onValueChange = { text = it },
                modifier = Modifier.weight(1f),
                label = { Text("PC로 보낼 글자") },
                enabled = enabled,
                maxLines = 3,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { sendCurrentText() }),
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = { sendCurrentText() },
                enabled = enabled,
                modifier = Modifier.height(56.dp),
                contentPadding = PaddingValues(horizontal = 12.dp),
            ) {
                Text("전송")
            }
        }

        Spacer(Modifier.height(14.dp))
        Text("특수 키", style = MaterialTheme.typography.titleSmall)
        Spacer(Modifier.height(6.dp))
        KeyRow(
            items = listOf("ESC" to "Esc", "TAB" to "Tab", "ENTER" to "Enter", "BACKSPACE" to "⌫ 지우기"),
            enabled = enabled,
            manager = manager,
        )
        Spacer(Modifier.height(6.dp))
        KeyRow(
            items = listOf("UP" to "▲ 위", "DOWN" to "▼ 아래", "LEFT" to "◀ 왼쪽", "RIGHT" to "▶ 오른쪽"),
            enabled = enabled,
            manager = manager,
        )
        Spacer(Modifier.height(6.dp))
        KeyRow(
            items = listOf("DELETE" to "Delete", "SPACE" to "Space", "HOME" to "Home", "END" to "End"),
            enabled = enabled,
            manager = manager,
        )
        Spacer(Modifier.height(6.dp))
        KeyRow(
            items = listOf("PAGEUP" to "PgUp", "PAGEDOWN" to "PgDn", "PRINTSCREEN" to "PrtSc", "F5" to "F5"),
            enabled = enabled,
            manager = manager,
        )

        Spacer(Modifier.height(14.dp))
        Text("자주 쓰는 단축키", style = MaterialTheme.typography.titleSmall)
        Spacer(Modifier.height(6.dp))
        val shortcuts: List<List<Pair<List<String>, String>>> = listOf(
            listOf(
                listOf("CTRL", "C") to "복사",
                listOf("CTRL", "V") to "붙여넣기",
                listOf("CTRL", "X") to "잘라내기",
            ),
            listOf(
                listOf("CTRL", "Z") to "실행 취소",
                listOf("CTRL", "A") to "전체 선택",
                listOf("CTRL", "S") to "저장",
            ),
            listOf(
                listOf("ALT", "TAB") to "창 전환",
                listOf("ALT", "F4") to "창 닫기",
                listOf("WIN", "D") to "바탕화면",
            ),
            listOf(
                listOf("CTRL", "SHIFT", "ESC") to "작업 관리자",
                listOf("CTRL", "W") to "탭 닫기",
                listOf("WIN", "E") to "파일 탐색기",
            ),
        )
        shortcuts.forEach { row ->
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                row.forEach { (keys, label) ->
                    FilledTonalButton(
                        onClick = { manager.sendKeys(*keys.toTypedArray()) },
                        enabled = enabled,
                        modifier = Modifier
                            .weight(1f)
                            .height(60.dp),
                        contentPadding = PaddingValues(4.dp),
                    ) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(
                                label,
                                style = MaterialTheme.typography.labelMedium,
                                maxLines = 1,
                                textAlign = TextAlign.Center,
                            )
                            Text(
                                keys.joinToString("+"),
                                style = MaterialTheme.typography.labelSmall,
                                maxLines = 1,
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
        }

        Spacer(Modifier.height(6.dp))
        Text(
            "한글은 휴대폰 키보드로 입력하고 [전송]을 누르면 PC에 그대로 입력돼요.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun KeyRow(
    items: List<Pair<String, String>>,
    enabled: Boolean,
    manager: BtConnectionManager,
) {
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        items.forEach { (key, label) ->
            FilledTonalButton(
                onClick = { manager.sendKeys(key) },
                enabled = enabled,
                modifier = Modifier
                    .weight(1f)
                    .height(52.dp),
                contentPadding = PaddingValues(2.dp),
            ) {
                Text(label, maxLines = 1, style = MaterialTheme.typography.labelMedium, textAlign = TextAlign.Center)
            }
        }
    }
}
