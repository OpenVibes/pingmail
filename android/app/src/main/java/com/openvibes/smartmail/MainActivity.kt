package com.openvibes.smartmail

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.ui.C
import com.openvibes.smartmail.ui.ComposeScreen
import com.openvibes.smartmail.ui.InboxScreen
import com.openvibes.smartmail.ui.MailScreen
import com.openvibes.smartmail.ui.SendersScreen
import com.openvibes.smartmail.ui.SettingsScreen
import com.openvibes.smartmail.ui.SignInScreen
import com.openvibes.smartmail.ui.SmartMailTheme
import com.openvibes.smartmail.ui.WatchersScreen

class MainActivity : ComponentActivity() {
    private val model: AppModel by viewModels()
    private var afterPermission: (() -> Unit)? = null

    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        val cb = afterPermission
        afterPermission = null
        cb?.invoke()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(
            SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        Notify.channels(this)
        PollWorker.schedule(this)
        LiveService.apply(this)
        if (savedInstanceState == null) handle(intent)

        setContent {
            SmartMailTheme {
                BackHandler(enabled = model.stack.size > 1) { model.back() }
                CompositionLocalProvider(LocalContentColor provides C.text) {
                    Box(Modifier.fillMaxSize().background(C.bg)) {
                        AnimatedContent(
                            targetState = model.screen,
                            transitionSpec = { fadeIn() togetherWith fadeOut() },
                            label = "screen",
                        ) { screen ->
                            when (screen) {
                                is Screen.SignIn -> SignInScreen(
                                    model = model,
                                    askNotificationsStep = screen.askNotifications,
                                    requestNotifications = { onDone ->
                                        if (Build.VERSION.SDK_INT >= 33) {
                                            afterPermission = onDone
                                            askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                                        } else {
                                            onDone()
                                        }
                                    },
                                )
                                is Screen.Inbox -> InboxScreen(model)
                                is Screen.Mail -> MailScreen(model, screen.id)
                                is Screen.Watchers -> WatchersScreen(model)
                                is Screen.Settings -> SettingsScreen(model)
                                is Screen.Senders -> SendersScreen(model)
                                is Screen.Compose -> ComposeScreen(model, screen.to)
                            }
                        }

                        model.toast?.let { toast ->
                            Row(
                                Modifier
                                    .align(Alignment.BottomCenter)
                                    .navigationBarsPadding()
                                    .imePadding()
                                    .padding(bottom = 78.dp, start = 16.dp, end = 16.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(C.surface2)
                                    .border(1.dp, C.line2, RoundedCornerShape(8.dp))
                                    .padding(start = 14.dp, end = if (toast.action.isEmpty()) 14.dp else 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    toast.text,
                                    color = C.text,
                                    fontSize = 13.5.sp,
                                    modifier = Modifier.weight(1f, fill = false).padding(vertical = 11.dp),
                                )
                                if (toast.action.isNotEmpty()) {
                                    TextButton(onClick = { model.toast = null; toast.run() }) {
                                        Text(toast.action, color = C.accent, fontWeight = FontWeight.SemiBold, fontSize = 13.5.sp)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent?) {
        intent ?: return
        if (BuildConfig.DEBUG && hasTestHooks(intent)) {
            val notifyRaw = intent.getStringExtra("test_notify")
            val notifyId = notifyRaw?.toLongOrNull() ?: intent.getLongExtra("test_notify", 0L)
            model.runTestHook(
                server = intent.getStringExtra("test_server"),
                email = intent.getStringExtra("test_email"),
                password = intent.getStringExtra("test_password"),
                open = intent.getStringExtra("test_open"),
                notifyMailId = notifyId,
                feed = intent.getStringExtra("test_feed") != null,
            )
            return
        }
        val mailId = intent.getLongExtra(EXTRA_MAIL, 0L)
        if (mailId > 0L && model.store.signedIn) {
            model.goRoot(Screen.Inbox)
            model.openMail(mailId)
        }
    }

    private fun hasTestHooks(intent: Intent): Boolean =
        intent.hasExtra("test_server") || intent.hasExtra("test_email") ||
            intent.hasExtra("test_password") || intent.hasExtra("test_open") ||
            intent.hasExtra("test_notify") || intent.hasExtra("test_feed")
}
