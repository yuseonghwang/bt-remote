package com.btremote.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.btremote.app.ui.BtRemoteApp
import com.btremote.app.ui.BtRemoteTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            BtRemoteTheme {
                BtRemoteApp()
            }
        }
    }
}
