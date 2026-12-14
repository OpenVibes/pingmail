package com.openvibes.smartmail.ui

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import com.openvibes.smartmail.Screen
import com.openvibes.smartmail.Watcher
import com.openvibes.smartmail.priorityWord
import com.openvibes.smartmail.relative

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun WatchersScreen(model: AppModel) {
    val context = LocalContext.current
    val webUrl = model.store.server.trimEnd('/') + "/app/#watchers"

    LaunchedEffect(Unit) {
        if (model.watchers.isEmpty()) model.refreshWatchers()
    }

    Column(Modifier.fillMaxSize().background(C.bg)) {
        // Top bar
        Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
            Row(
                Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Watchers", color = C.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                TextButton(onClick = { openWeb(context, webUrl) }) {
                    Text("Edit in web", color = C.accent, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                    Spacer(Modifier.width(4.dp))
                    Icon(Icons.Outlined.OpenInNew, contentDescription = null, tint = C.accent, modifier = Modifier.size(14.dp))
                }
            }
            HorizontalDivider(color = C.line)
        }

        PullToRefreshBox(
            isRefreshing = model.loadingWatchers,
            onRefresh = { model.refreshWatchers() },
            modifier = Modifier.weight(1f).fillMaxWidth(),
        ) {
            Column(Modifier.fillMaxSize()) {
                model.watchersError?.let { err ->
                    ErrorBanner(err, onRetry = { model.refreshWatchers() })
                }
                if (!model.loadingWatchers && model.watchers.isEmpty() && model.watchersError == null) {
                    Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                            EmptyState(
                                title = "No watchers yet",
                                detail = "Add RSS, page, HTTP, GitHub release, or heartbeat watchers in the web app.",
                            )
                            OutlinedButton(
                                onClick = { openWeb(context, webUrl) },
                                shape = SmallRadius,
                                border = androidx.compose.foundation.BorderStroke(1.dp, SolidColor(C.accent)),
                                colors = ButtonDefaults.outlinedButtonColors(contentColor = C.accent),
                            ) {
                                Text("Open web app")
                                Spacer(Modifier.width(6.dp))
                                Icon(Icons.Outlined.OpenInNew, contentDescription = null, modifier = Modifier.size(15.dp))
                            }
                        }
                    }
                } else {
                    LazyColumn(
                        Modifier.fillMaxSize(),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(model.watchers, key = { it.id }) { watcher ->
                            WatcherCard(
                                watcher = watcher,
                                running = model.runningWatchers[watcher.id] == true,
                                onToggle = { enabled -> model.toggleWatcher(watcher, enabled) },
                                onRun = { model.runWatcher(watcher) },
                            )
                        }
                        item(key = "web-footer") {
                            Row(
                                Modifier
                                    .fillMaxWidth()
                                    .clip(SmallRadius)
                                    .background(C.surface)
                                    .border(1.dp, C.line, SmallRadius)
                                    .clickable { openWeb(context, webUrl) }
                                    .padding(horizontal = 14.dp, vertical = 12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text("Create or edit watchers in the web app", color = C.muted, fontSize = 13.5.sp, modifier = Modifier.weight(1f))
                                Icon(Icons.Outlined.OpenInNew, contentDescription = null, tint = C.accent, modifier = Modifier.size(16.dp))
                            }
                        }
                    }
                }
            }
        }

        BottomNav(
            active = "watchers",
            needsCount = model.counts.needs,
            onInbox = { model.goRoot(Screen.Inbox); model.refreshInbox(silent = true) },
            onWatchers = { model.refreshWatchers() },
            onSettings = { model.goRoot(Screen.Settings); model.refreshSettings() },
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WatcherCard(
    watcher: Watcher,
    running: Boolean,
    onToggle: (Boolean) -> Unit,
    onRun: () -> Unit,
) {
    val target = watcherTarget(watcher)
    Column(
        Modifier
            .fillMaxWidth()
            .clip(CardRadius)
            .background(C.surface)
            .border(1.dp, C.line, CardRadius)
            .padding(14.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(
                    watcher.name,
                    color = if (watcher.enabled) C.text else C.muted,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                if (target.isNotEmpty()) {
                    Spacer(Modifier.height(2.dp))
                    Text(target, color = C.muted, fontSize = 12.sp, fontFamily = Mono, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            Spacer(Modifier.width(10.dp))
            Switch(checked = watcher.enabled, onCheckedChange = onToggle, colors = switchColors())
        }

        Spacer(Modifier.height(8.dp))

        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Pill(watcher.kind.uppercase(), color = C.accent, bg = C.accentSoft, border = C.accent.copy(alpha = 0.35f))
            Pill(priorityWord(watcher.priority), color = C.priority(watcher.priority), bg = C.prioritySoft(watcher.priority), border = C.line)
            Pill(intervalLabel(watcher.intervalS), color = C.muted, bg = C.bg, border = C.line)
            watcher.labels.forEach { lbl ->
                Pill("#$lbl", color = C.muted, bg = C.bg, border = C.line)
            }
        }

        if (watcher.lastError.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            Text(
                watcher.lastError,
                color = if (watcher.lastOk == false) C.urgent else C.muted,
                fontSize = 12.5.sp,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }

        Spacer(Modifier.height(10.dp))
        HorizontalDivider(color = C.line)
        Spacer(Modifier.height(8.dp))

        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                val statusWord = when (watcher.lastOk) {
                    true -> "OK"
                    false -> "Error"
                    null -> "Not run yet"
                }
                val statusColor = when (watcher.lastOk) {
                    true -> C.success
                    false -> C.urgent
                    null -> C.faint
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(statusWord, color = statusColor, fontSize = 12.sp, fontWeight = FontWeight.Medium)
                    if (watcher.lastRunAt != null) {
                        Text(" · ${relative(watcher.lastRunAt)}", color = C.muted, fontSize = 12.sp)
                    }
                    if (watcher.found > 0) {
                        Text(" · ${watcher.found} found", color = C.faint, fontSize = 12.sp)
                    }
                }
                if (watcher.enabled && watcher.nextRunAt != null) {
                    Text("Next ${relative(watcher.nextRunAt)}", color = C.faint, fontSize = 11.5.sp)
                }
            }
            OutlinedButton(
                onClick = onRun,
                enabled = !running,
                shape = SmallRadius,
                border = androidx.compose.foundation.BorderStroke(1.dp, SolidColor(C.line2)),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = C.text),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 6.dp),
            ) {
                if (running) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Running", fontSize = 12.5.sp)
                } else {
                    Icon(Icons.Outlined.PlayArrow, contentDescription = null, tint = C.accent, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Run now", fontSize = 12.5.sp)
                }
            }
        }
    }
}

private fun watcherTarget(w: Watcher): String = when (w.kind) {
    "github" -> w.config["repo"].orEmpty()
    "heartbeat" -> w.config["every_s"]?.toIntOrNull()?.let { "Heartbeat every ${intervalLabel(it)}" } ?: ""
    else -> w.config["url"].orEmpty()
}

private fun intervalLabel(sec: Int): String = when {
    sec < 60 -> "${sec}s"
    sec < 3600 -> "${sec / 60}m"
    sec % 3600 == 0 -> "${sec / 3600}h"
    else -> "${sec / 60}m"
}
