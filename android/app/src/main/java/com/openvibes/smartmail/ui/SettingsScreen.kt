package com.openvibes.smartmail.ui

import android.content.Intent
import android.provider.Settings as AndroidSettings
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.NotificationsOff
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.PeopleOutline
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.TimePickerDefaults
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.AppModel
import com.openvibes.smartmail.LiveService
import com.openvibes.smartmail.Notify
import com.openvibes.smartmail.Screen
import com.openvibes.smartmail.Sender
import com.openvibes.smartmail.Settings
import com.openvibes.smartmail.priorityWord
import com.openvibes.smartmail.shortTime
import java.util.Locale

private val NOTIFY_LEVELS = listOf("urgent", "high", "normal", "low", "never")
private val AUTO_ARCHIVE_DAYS = listOf(0, 3, 7, 14, 30)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(model: AppModel) {
    val context = LocalContext.current
    val liveStatus by LiveService.status.collectAsState()
    val notificationsAllowed = remember(model.screen) { Notify.allowed(context) }
    var editingTime by remember { mutableStateOf<Pair<String, String>?>(null) } // ("quiet_from"|"quiet_to"|"digest", current HH:MM)
    var confirmSignOut by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        model.refreshSettings()
    }

    val s = model.serverSettings

    Column(Modifier.fillMaxSize().background(C.bg)) {
        // Top bar
        Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
            Row(
                Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Settings", color = C.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                TextButton(onClick = { openWeb(context, model.store.server.trimEnd('/') + "/app/") }) {
                    Text("Web app", color = C.accent, fontSize = 13.sp)
                    Spacer(Modifier.width(4.dp))
                    Icon(Icons.Outlined.OpenInNew, contentDescription = null, tint = C.accent, modifier = Modifier.size(14.dp))
                }
            }
            HorizontalDivider(color = C.line)
        }

        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            if (!notificationsAllowed) {
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(CardRadius)
                        .background(C.highSoft)
                        .border(1.dp, C.high.copy(alpha = 0.4f), CardRadius)
                        .padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.NotificationsOff, contentDescription = null, tint = C.high, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Notifications are off", color = C.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                        Text("Enable them in Android settings to receive priority alerts.", color = C.muted, fontSize = 12.5.sp)
                    }
                    TextButton(onClick = {
                        val i = Intent(AndroidSettings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(AndroidSettings.EXTRA_APP_PACKAGE, context.packageName)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        try { context.startActivity(i) } catch (_: Exception) { }
                    }) {
                        Text("Enable", color = C.high, fontWeight = FontWeight.SemiBold)
                    }
                }
            }

            // Account section
            SettingsSection("Account") {
                Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    SenderTile(model.store.name.ifBlank { model.store.email }, kind = "user", size = 40.dp)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(model.store.name.ifBlank { model.store.email }, color = C.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                        Text(model.store.email, color = C.muted, fontSize = 13.sp)
                        Text(model.store.server.trimEnd('/'), color = C.faint, fontSize = 12.sp, fontFamily = Mono)
                    }
                    if (model.store.role.isNotEmpty()) {
                        Pill(model.store.role, color = C.accent, bg = C.accentSoft, border = C.accent.copy(alpha = 0.35f))
                    }
                }
            }

            // Notifications section
            SettingsSection("Notifications") {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text("Live mode", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        Text(
                            if (model.liveMode) liveStatus else "Hold the event stream open for instant alerts. Off polls every 15 min.",
                            color = if (model.liveMode && liveStatus.startsWith("Connected")) C.success else C.muted,
                            fontSize = 12.5.sp,
                            lineHeight = 17.sp,
                        )
                    }
                    Spacer(Modifier.width(12.dp))
                    Switch(checked = model.liveMode, onCheckedChange = { model.setLive(it) }, colors = switchColors())
                }

                HorizontalDivider(color = C.line)

                // Per-sender link
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable {
                            model.open(Screen.Senders)
                            model.refreshSenders()
                        }
                        .padding(horizontal = 14.dp, vertical = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.PeopleOutline, contentDescription = null, tint = C.muted, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Senders", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        Text("Per-sender mute and minimum priority", color = C.muted, fontSize = 12.5.sp)
                    }
                    Icon(Icons.AutoMirrored.Outlined.KeyboardArrowRight, contentDescription = null, tint = C.faint)
                }

                HorizontalDivider(color = C.line)

                // Agents: one Android channel per agent mailbox, tuned in Android's own settings
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable {
                            val i = Intent(AndroidSettings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(AndroidSettings.EXTRA_APP_PACKAGE, context.packageName)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            try { context.startActivity(i) } catch (_: Exception) { }
                        }
                        .padding(horizontal = 14.dp, vertical = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.SmartToy, contentDescription = null, tint = C.muted, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Agents", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        Text(
                            when (val n = model.mailboxes.size) {
                                0 -> "Each agent mailbox gets its own channel. Mute one in Android settings."
                                1 -> "1 agent on its own channel. Mute or tune it in Android settings."
                                else -> "$n agents, each on its own channel. Mute or tune one in Android settings."
                            },
                            color = C.muted,
                            fontSize = 12.5.sp,
                        )
                    }
                    Icon(Icons.AutoMirrored.Outlined.OpenInNew, contentDescription = null, tint = C.faint, modifier = Modifier.size(16.dp))
                }

                model.settingsError?.let { err ->
                    HorizontalDivider(color = C.line)
                    ErrorBanner(err, onRetry = { model.refreshSettings() })
                }

                if (s != null) {
                    HorizontalDivider(color = C.line)
                    // Quiet hours
                    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("Quiet hours", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                                Text("Only urgent mail sounds during quiet hours", color = C.muted, fontSize = 12.5.sp)
                            }
                            Spacer(Modifier.width(12.dp))
                            Switch(
                                checked = s.quietHours.on,
                                onCheckedChange = { on -> model.saveSettings(s.copy(quietHours = s.quietHours.copy(on = on))) },
                                colors = switchColors(),
                            )
                        }
                        if (s.quietHours.on) {
                            Spacer(Modifier.height(10.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                TimeChip("From", s.quietHours.from, Modifier.weight(1f)) {
                                    editingTime = "quiet_from" to s.quietHours.from
                                }
                                TimeChip("To", s.quietHours.to, Modifier.weight(1f)) {
                                    editingTime = "quiet_to" to s.quietHours.to
                                }
                            }
                        }
                    }

                    HorizontalDivider(color = C.line)

                    // Daily digest
                    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("Daily digest", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                                Text("Morning summary of yesterday's unread normal & low mail", color = C.muted, fontSize = 12.5.sp)
                            }
                            Spacer(Modifier.width(12.dp))
                            Switch(
                                checked = s.digest.on,
                                onCheckedChange = { on -> model.saveSettings(s.copy(digest = s.digest.copy(on = on))) },
                                colors = switchColors(),
                            )
                        }
                        if (s.digest.on) {
                            Spacer(Modifier.height(10.dp))
                            TimeChip("Send at", s.digest.at, Modifier.fillMaxWidth()) {
                                editingTime = "digest" to s.digest.at
                            }
                        }
                    }

                    HorizontalDivider(color = C.line)

                    // Default notify threshold
                    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp)) {
                        Text("Default notify from", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        Text("Lowest priority for new senders", color = C.muted, fontSize = 12.5.sp)
                        Spacer(Modifier.height(8.dp))
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            for (lvl in NOTIFY_LEVELS) {
                                val selected = s.defaultNotify == lvl
                                Pill(
                                    text = priorityWord(lvl),
                                    color = if (selected) C.accentInk else C.muted,
                                    bg = if (selected) C.accent else C.bg,
                                    border = if (selected) C.accent else C.line2,
                                    modifier = Modifier.clickable { model.saveSettings(s.copy(defaultNotify = lvl)) },
                                )
                            }
                        }
                    }

                    HorizontalDivider(color = C.line)

                    // Auto-archive low priority
                    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp)) {
                        Text("Auto-archive read low mail", color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                        Spacer(Modifier.height(8.dp))
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            for (d in AUTO_ARCHIVE_DAYS) {
                                val selected = s.autoArchiveLowDays == d
                                Pill(
                                    text = if (d == 0) "Never" else "$d days",
                                    color = if (selected) C.accentInk else C.muted,
                                    bg = if (selected) C.accent else C.bg,
                                    border = if (selected) C.accent else C.line2,
                                    modifier = Modifier.clickable { model.saveSettings(s.copy(autoArchiveLowDays = d)) },
                                )
                            }
                        }
                    }
                }
            }

            // Sign out
            OutlinedButton(
                onClick = { confirmSignOut = true },
                shape = SmallRadius,
                border = androidx.compose.foundation.BorderStroke(1.dp, SolidColor(C.urgent.copy(alpha = 0.45f))),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = C.urgent),
                modifier = Modifier.fillMaxWidth().height(46.dp),
            ) {
                Text("Sign out", fontWeight = FontWeight.SemiBold)
            }
        }

        BottomNav(
            active = "settings",
            needsCount = model.counts.needs,
            onInbox = { model.goRoot(Screen.Inbox); model.refreshInbox(silent = true) },
            onWatchers = { model.goRoot(Screen.Watchers); model.refreshWatchers() },
            onSettings = { model.refreshSettings() },
        )
    }

    editingTime?.let { (field, current) ->
        if (s != null) {
            TimePickerDialog(
                title = when (field) {
                    "quiet_from" -> "Quiet hours start"
                    "quiet_to" -> "Quiet hours end"
                    else -> "Daily digest time"
                },
                initial = current,
                onConfirm = { picked ->
                    val next: Settings = when (field) {
                        "quiet_from" -> s.copy(quietHours = s.quietHours.copy(from = picked))
                        "quiet_to" -> s.copy(quietHours = s.quietHours.copy(to = picked))
                        else -> s.copy(digest = s.digest.copy(at = picked))
                    }
                    model.saveSettings(next)
                    editingTime = null
                },
                onDismiss = { editingTime = null },
            )
        }
    }

    if (confirmSignOut) {
        AlertDialog(
            onDismissRequest = { confirmSignOut = false },
            containerColor = C.surface,
            titleContentColor = C.text,
            textContentColor = C.muted,
            title = { Text("Sign out?") },
            text = { Text("This stops notifications on this phone until you sign in again.") },
            confirmButton = {
                Button(
                    onClick = { confirmSignOut = false; model.signOut() },
                    shape = SmallRadius,
                    colors = ButtonDefaults.buttonColors(containerColor = C.urgent, contentColor = C.bg),
                ) { Text("Sign out", fontWeight = FontWeight.SemiBold) }
            },
            dismissButton = {
                TextButton(onClick = { confirmSignOut = false }) { Text("Cancel", color = C.muted) }
            },
        )
    }
}

@Composable
private fun SettingsSection(title: String, content: @Composable () -> Unit) {
    Column {
        Kicker(title, modifier = Modifier.padding(bottom = 8.dp, start = 2.dp))
        Column(
            Modifier
                .fillMaxWidth()
                .clip(CardRadius)
                .background(C.surface)
                .border(1.dp, C.line, CardRadius)
        ) {
            content()
        }
    }
}

@Composable
private fun TimeChip(label: String, value: String, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Row(
        modifier
            .clip(SmallRadius)
            .background(C.bg)
            .border(1.dp, C.line2, SmallRadius)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, color = C.muted, fontSize = 13.sp, modifier = Modifier.weight(1f))
        Text(value, color = C.accent, fontSize = 14.sp, fontFamily = Mono, fontWeight = FontWeight.SemiBold)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TimePickerDialog(
    title: String,
    initial: String,
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val parts = initial.split(":")
    val state = rememberTimePickerState(
        initialHour = parts.getOrNull(0)?.toIntOrNull()?.coerceIn(0, 23) ?: 8,
        initialMinute = parts.getOrNull(1)?.toIntOrNull()?.coerceIn(0, 59) ?: 0,
        is24Hour = true,
    )
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = C.surface,
        titleContentColor = C.text,
        title = { Text(title, fontSize = 16.sp, fontWeight = FontWeight.SemiBold) },
        text = {
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                TimePicker(
                    state = state,
                    colors = TimePickerDefaults.colors(
                        clockDialColor = C.bg,
                        selectorColor = C.accent,
                        containerColor = C.surface,
                        timeSelectorSelectedContainerColor = C.accentSoft,
                        timeSelectorUnselectedContainerColor = C.bg,
                        timeSelectorSelectedContentColor = C.accent,
                        timeSelectorUnselectedContentColor = C.text,
                    ),
                )
            }
        },
        confirmButton = {
            Button(
                onClick = { onConfirm(String.format(Locale.ENGLISH, "%02d:%02d", state.hour, state.minute)) },
                shape = SmallRadius,
                colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
            ) { Text("Save", fontWeight = FontWeight.SemiBold) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Cancel", color = C.muted) }
        },
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SendersScreen(model: AppModel) {
    LaunchedEffect(Unit) {
        if (model.senders.isEmpty()) model.refreshSenders()
    }

    Column(Modifier.fillMaxSize().background(C.bg)) {
        Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
            Row(
                Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { model.back() }) {
                    Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = C.text)
                }
                Text("Senders", color = C.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            }
            HorizontalDivider(color = C.line)
        }

        PullToRefreshBox(
            isRefreshing = model.loadingSenders,
            onRefresh = { model.refreshSenders() },
            modifier = Modifier.weight(1f).fillMaxWidth().navigationBarsPadding(),
        ) {
            Column(Modifier.fillMaxSize()) {
                model.sendersError?.let { err ->
                    ErrorBanner(err, onRetry = { model.refreshSenders() })
                }
                if (!model.loadingSenders && model.senders.isEmpty() && model.sendersError == null) {
                    Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                        EmptyState("No senders yet", "Senders appear here as soon as they mail you.")
                    }
                } else {
                    LazyColumn(
                        Modifier.fillMaxSize(),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(model.senders, key = { it.id }) { sender ->
                            SenderCard(
                                sender = sender,
                                onMute = { muted -> model.updateSender(sender, muted = muted) },
                                onNotify = { level -> model.updateSender(sender, notify = level) },
                            )
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SenderCard(
    sender: Sender,
    onMute: (Boolean) -> Unit,
    onNotify: (String) -> Unit,
) {
    Column(
        Modifier
            .fillMaxWidth()
            .clip(CardRadius)
            .background(C.surface)
            .border(1.dp, C.line, CardRadius)
            .padding(14.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            SenderTile(name = sender.name, kind = sender.kind, emoji = sender.emoji, size = 38.dp)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    sender.name,
                    color = if (sender.muted) C.muted else C.text,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                val meta = buildString {
                    if (sender.kind.isNotEmpty()) append(sender.kind)
                    if (sender.count > 0) {
                        if (isNotEmpty()) append(" · ")
                        append("${sender.count} mail")
                        if (sender.count != 1) append("s")
                    }
                    if (sender.lastAt != null) {
                        if (isNotEmpty()) append(" · ")
                        append(shortTime(sender.lastAt))
                    }
                }
                if (meta.isNotEmpty()) Text(meta, color = C.muted, fontSize = 12.sp)
            }
            Column(horizontalAlignment = Alignment.End) {
                Text("Mute", color = C.faint, fontSize = 11.sp)
                Switch(checked = sender.muted, onCheckedChange = onMute, colors = switchColors())
            }
        }

        Spacer(Modifier.height(10.dp))
        HorizontalDivider(color = C.line)
        Spacer(Modifier.height(10.dp))

        if (sender.muted) {
            Text("Muted: new mail skips Inbox (archived) and never notifies.", color = C.muted, fontSize = 12.5.sp)
        } else {
            Kicker("Notify from")
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                for (lvl in NOTIFY_LEVELS) {
                    val selected = sender.notify == lvl
                    Pill(
                        text = priorityWord(lvl),
                        color = if (selected) C.accentInk else C.muted,
                        bg = if (selected) C.accent else C.bg,
                        border = if (selected) C.accent else C.line2,
                        modifier = Modifier.clickable { onNotify(lvl) },
                    )
                }
            }
        }
    }
}
