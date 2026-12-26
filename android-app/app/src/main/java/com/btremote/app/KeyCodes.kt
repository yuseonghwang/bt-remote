package com.btremote.app

import android.view.KeyEvent

/**
 * Key names accepted by the PC server (pc-server/btremote/actions.py) mapped
 * to Android KeyEvent codes for reference / local keyboard handling.
 * The Python test-suite checks this whitelist matches the server.
 */
object KeyCodes {
    val MODIFIERS = setOf("CTRL", "ALT", "SHIFT", "WIN")

    val NAMED_KEYS: Map<String, Int> = mapOf(
        "ENTER" to KeyEvent.KEYCODE_ENTER,
        "BACKSPACE" to KeyEvent.KEYCODE_DEL,
        "DELETE" to KeyEvent.KEYCODE_FORWARD_DEL,
        "TAB" to KeyEvent.KEYCODE_TAB,
        "ESC" to KeyEvent.KEYCODE_ESCAPE,
        "SPACE" to KeyEvent.KEYCODE_SPACE,
        "UP" to KeyEvent.KEYCODE_DPAD_UP,
        "DOWN" to KeyEvent.KEYCODE_DPAD_DOWN,
        "LEFT" to KeyEvent.KEYCODE_DPAD_LEFT,
        "RIGHT" to KeyEvent.KEYCODE_DPAD_RIGHT,
        "HOME" to KeyEvent.KEYCODE_MOVE_HOME,
        "END" to KeyEvent.KEYCODE_MOVE_END,
        "PAGEUP" to KeyEvent.KEYCODE_PAGE_UP,
        "PAGEDOWN" to KeyEvent.KEYCODE_PAGE_DOWN,
        "PRINTSCREEN" to KeyEvent.KEYCODE_SYSRQ,
        "INSERT" to KeyEvent.KEYCODE_INSERT,
        "CAPSLOCK" to KeyEvent.KEYCODE_CAPS_LOCK,
        "F1" to KeyEvent.KEYCODE_F1,
        "F2" to KeyEvent.KEYCODE_F2,
        "F3" to KeyEvent.KEYCODE_F3,
        "F4" to KeyEvent.KEYCODE_F4,
        "F5" to KeyEvent.KEYCODE_F5,
        "F6" to KeyEvent.KEYCODE_F6,
        "F7" to KeyEvent.KEYCODE_F7,
        "F8" to KeyEvent.KEYCODE_F8,
        "F9" to KeyEvent.KEYCODE_F9,
        "F10" to KeyEvent.KEYCODE_F10,
        "F11" to KeyEvent.KEYCODE_F11,
        "F12" to KeyEvent.KEYCODE_F12,
        "A" to KeyEvent.KEYCODE_A,
        "B" to KeyEvent.KEYCODE_B,
        "C" to KeyEvent.KEYCODE_C,
        "D" to KeyEvent.KEYCODE_D,
        "E" to KeyEvent.KEYCODE_E,
        "F" to KeyEvent.KEYCODE_F,
        "G" to KeyEvent.KEYCODE_G,
        "H" to KeyEvent.KEYCODE_H,
        "I" to KeyEvent.KEYCODE_I,
        "J" to KeyEvent.KEYCODE_J,
        "K" to KeyEvent.KEYCODE_K,
        "L" to KeyEvent.KEYCODE_L,
        "M" to KeyEvent.KEYCODE_M,
        "N" to KeyEvent.KEYCODE_N,
        "O" to KeyEvent.KEYCODE_O,
        "P" to KeyEvent.KEYCODE_P,
        "Q" to KeyEvent.KEYCODE_Q,
        "R" to KeyEvent.KEYCODE_R,
        "S" to KeyEvent.KEYCODE_S,
        "T" to KeyEvent.KEYCODE_T,
        "U" to KeyEvent.KEYCODE_U,
        "V" to KeyEvent.KEYCODE_V,
        "W" to KeyEvent.KEYCODE_W,
        "X" to KeyEvent.KEYCODE_X,
        "Y" to KeyEvent.KEYCODE_Y,
        "Z" to KeyEvent.KEYCODE_Z,
        "0" to KeyEvent.KEYCODE_0,
        "1" to KeyEvent.KEYCODE_1,
        "2" to KeyEvent.KEYCODE_2,
        "3" to KeyEvent.KEYCODE_3,
        "4" to KeyEvent.KEYCODE_4,
        "5" to KeyEvent.KEYCODE_5,
        "6" to KeyEvent.KEYCODE_6,
        "7" to KeyEvent.KEYCODE_7,
        "8" to KeyEvent.KEYCODE_8,
        "9" to KeyEvent.KEYCODE_9,
    )

    fun isKnown(name: String): Boolean = name.uppercase() in MODIFIERS || name.uppercase() in NAMED_KEYS
}
