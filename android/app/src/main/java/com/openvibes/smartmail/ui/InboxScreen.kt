package com.openvibes.smartmail.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Archive
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Label
import androidx.compose.material.icons.outlined.Menu
import androidx.compose.material.icons.outlined.MarkEmailUnread
import androidx.compose.material.icons.outlined.NotificationsActive
import androidx.compose.material.icons.outlined.PeopleOutline
import androidx.compose.material.icons.outlined.Radar
import androidx.compose.material.icons.outlined.RestoreFromTrash
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Send
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material.icons.outlined.Unarchive
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberDrawerState
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.AppModel
import com.openvibes.smartmail.MAIL_VIEWS
import com.openvibes.smartmail.Mail
import com.openvibes.smartmail.Screen
import com.openvibes.smartmail.isoUtc
import com.openvibes.smartmail.priorityWord
import com.openvibes.smartmail.shortTime
import com.openvibes.smartmail.threadLine
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InboxScreen(model: AppModel) {
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    var searching by remember { mutableStateOf(model.searchQuery.isNotEmpty()) }
    var draftQuery by remember { mutableStateOf(model.searchQuery) }
    var snoozingMail by remember { mutableStateOf<Mail?>(null) }

    LaunchedEffect(draftQuery) {
        if (draftQuery != model.searchQuery) {
            delay(280)
            model.updateSearch(draftQuery)
        }
    }

    ModalNavigationDrawer(
        drawerState = drawer,
        drawerContent = {
            InboxDrawer(
                model = model,
                onPickView = { view ->
                    model.selectView(view)
                    scope.launch { drawer.close() }
                },
                onPickLabel = { label ->
                    model.selectLabel(label)
                    scope.launch { drawer.close() }
                },
                onPickMailbox = { name ->
                    model.selectMailbox(name)
                    scope.launch { drawer.close() }
                },
                onOpen = { screen ->
                    scope.launch { drawer.close() }
                    when (screen) {
                        is Screen.Watchers -> { model.goRoot(Screen.Watchers); model.refreshWatchers() }
                        is Screen.Settings -> { model.goRoot(Screen.Settings); model.refreshSettings() }
                        is Screen.Senders -> { model.open(Screen.Senders); model.refreshSenders() }
                        else -> model.open(screen)
                    }
                },
            )
        },
    ) {
        Column(Modifier.fillMaxSize().background(C.bg)) {
            // Top bar
            Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
                Row(
                    Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconButton(onClick = { scope.launch { drawer.open() } }) {
                        Icon(Icons.Outlined.Menu, contentDescription = "Views and labels", tint = C.text)
                    }
                    if (searching) {
                        OutlinedTextField(
                            value = draftQuery,
                            onValueChange = { draftQuery = it },
                            placeholder = { Text("Search mail…", color = C.faint, fontSize = 14.sp) },
                            singleLine = true,
                            colors = fieldColors(),
                            shape = SmallRadius,
                            trailingIcon = {
                                IconButton(onClick = {
                                    draftQuery = ""
                                    model.updateSearch("")
                                    searching = false
                                }) {
                                    Icon(Icons.Outlined.Close, contentDescription = "Close search", tint = C.muted)
                                }
                            },
                            modifier = Modifier.weight(1f).padding(end = 6.dp),
                        )
                    } else {
                        Column(Modifier.weight(1f).padding(start = 4.dp)) {
                            val inMailbox = model.activeView == "mailbox"
                            val viewTitle = if (inMailbox) model.mailboxTitle(model.activeMailbox)
                            else MAIL_VIEWS.firstOrNull { it.id == model.activeView }?.label ?: "Inbox"
                            Text(
                                if (model.activeLabel.isNotEmpty()) "#${model.activeLabel}" else viewTitle,
                                color = C.text,
                                fontSize = 18.sp,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            val sub = buildString {
                                if (model.activeLabel.isNotEmpty()) append(viewTitle)
                                else if (inMailbox) append("${model.activeMailbox}@agents")
                                else if (model.activeView == "inbox" && model.counts.unread > 0) append("${model.counts.unread} unread")
                                if (model.liveMode) {
                                    if (isNotEmpty()) append(" · ")
                                    append("Live")
                                }
                            }
                            if (sub.isNotEmpty()) {
                                Text(sub, color = if (model.liveMode && sub == "Live") C.accent else C.muted, fontSize = 11.5.sp)
                            }
                        }
                        IconButton(onClick = { searching = true }) {
                            Icon(Icons.Outlined.Search, contentDescription = "Search", tint = C.muted)
                        }
                    }
                }

                // Quick view switcher strip
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (model.activeView == "mailbox") {
                        item(key = "active-mailbox") {
                            Pill(
                                text = "${model.mailboxTitle(model.activeMailbox)} ×",
                                color = C.accentInk,
                                bg = C.accent,
                                border = C.accent,
                                modifier = Modifier.clickable { model.selectView("inbox") },
                            )
                        }
                    }
                    if (model.activeLabel.isNotEmpty()) {
                        item(key = "active-label") {
                            Pill(
                                text = "#${model.activeLabel} ×",
                                color = C.accent,
                                bg = C.accentSoft,
                                border = C.accent.copy(alpha = 0.5f),
                                modifier = Modifier.clickable { model.selectLabel("") },
                            )
                        }
                    }
                    items(MAIL_VIEWS, key = { it.id }) { v ->
                        val selected = model.activeView == v.id && model.activeLabel.isEmpty()
                        val badge = when (v.id) {
                            "inbox" -> model.counts.unread
                            "needs" -> model.counts.needs
                            "starred" -> model.counts.starred
                            "snoozed" -> model.counts.snoozed
                            else -> 0
                        }
                        val label = if (badge > 0) "${v.label} $badge" else v.label
                        Pill(
                            text = label,
                            color = if (selected) C.accentInk else C.muted,
                            bg = if (selected) C.accent else C.bg,
                            border = if (selected) C.accent else C.line,
                            modifier = Modifier.clickable { model.selectView(v.id) },
                        )
                    }
                }
                HorizontalDivider(color = C.line)
            }

            // Mail list
            PullToRefreshBox(
                isRefreshing = model.loadingMails,
                onRefresh = {
                    model.refreshInbox(silent = false)
                    model.refreshLabels()
                },
                modifier = Modifier.weight(1f).fillMaxWidth(),
            ) {
                Column(Modifier.fillMaxSize()) {
                    model.mailsError?.let { err ->
                        ErrorBanner(err, onRetry = { model.refreshInbox(silent = false) })
                    }
                    if (!model.loadingMails && model.mails.isEmpty() && model.mailsError == null) {
                        Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
                            EmptyState(
                                title = if (model.searchQuery.isNotBlank()) "No matching mail"
                                else if (model.activeView == "mailbox") "Nothing with ${model.mailboxTitle(model.activeMailbox)} yet"
                                else emptyTitle(model.activeView),
                                detail = if (model.searchQuery.isNotBlank()) "Try a different search or view."
                                else if (model.activeView == "mailbox") "Tap Write to send it your first mail."
                                else "Pull down to check for new mail.",
                            )
                        }
                    } else {
                        LazyColumn(Modifier.fillMaxSize()) {
                            items(model.mails, key = { it.id }) { mail ->
                                SwipeableMailRow(
                                    mail = mail,
                                    view = model.activeView,
                                    who = when {
                                        model.activeView == "mailbox" -> threadLine(mail, model.mailboxTitle(model.activeMailbox))
                                        mail.from.kind == "user" && mail.toMailbox != null -> "You → ${model.mailboxTitle(mail.toMailbox)}"
                                        else -> mail.from.name
                                    },
                                    onClick = { model.openMail(mail.id) },
                                    onSwipeRight = {
                                        when (model.activeView) {
                                            "archive" -> model.archiveMail(mail, archive = false)
                                            "trash" -> model.restoreMail(mail)
                                            else -> model.archiveMail(mail, archive = true)
                                        }
                                    },
                                    onSwipeLeft = { snoozingMail = mail },
                                )
                                HorizontalDivider(color = C.line)
                            }
                            if (model.hasMore) {
                                item(key = "load-more") {
                                    Box(
                                        Modifier.fillMaxWidth().padding(vertical = 14.dp),
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        if (model.loadingMore) {
                                            CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent, modifier = Modifier.size(20.dp))
                                        } else {
                                            TextButton(onClick = { model.loadMoreMails() }) {
                                                Text("Load older mail", color = C.accent, fontSize = 13.5.sp)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                ExtendedFloatingActionButton(
                    onClick = { model.compose(if (model.activeView == "mailbox") model.activeMailbox else "") },
                    icon = { Icon(Icons.Outlined.Edit, contentDescription = null) },
                    text = { Text("Write", fontWeight = FontWeight.SemiBold) },
                    containerColor = C.accent,
                    contentColor = C.accentInk,
                    modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp),
                )
            }

            BottomNav(
                active = "inbox",
                needsCount = model.counts.needs,
                onInbox = { model.refreshInbox(silent = false) },
                onWatchers = { model.goRoot(Screen.Watchers); model.refreshWatchers() },
                onSettings = { model.goRoot(Screen.Settings); model.refreshSettings() },
            )
        }
    }

    snoozingMail?.let { mail ->
        SnoozeSheet(
            isSnoozed = mail.snoozedUntil != null,
            onPick = { opt -> model.snoozeMail(mail, isoUtc(opt.until), opt.label) },
            onUnsnooze = { model.snoozeMail(mail, null) },
            onDismiss = { snoozingMail = null },
        )
    }
}

private fun emptyTitle(view: String) = when (view) {
    "needs" -> "Nothing needs you"
    "starred" -> "No starred mail"
    "snoozed" -> "Nothing snoozed"
    "archive" -> "Archive is empty"
    "sent" -> "No replies sent yet"
    "trash" -> "Trash is empty"
    else -> "Inbox is clear"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SwipeableMailRow(
    mail: Mail,
    view: String,
    who: String,
    onClick: () -> Unit,
    onSwipeRight: () -> Unit,
    onSwipeLeft: () -> Unit,
) {
    val state = rememberSwipeToDismissBoxState(
        confirmValueChange = { target ->
            when (target) {
                SwipeToDismissBoxValue.StartToEnd -> {
                    onSwipeRight()
                    true
                }
                SwipeToDismissBoxValue.EndToStart -> {
                    onSwipeLeft()
                    false
                }
                SwipeToDismissBoxValue.Settled -> false
            }
        }
    )

    SwipeToDismissBox(
        state = state,
        backgroundContent = {
            val dir = state.dismissDirection
            val bg = when (dir) {
                SwipeToDismissBoxValue.StartToEnd -> if (view == "trash") C.accentSoft else Color(0xFF15281C)
                SwipeToDismissBoxValue.EndToStart -> C.highSoft
                else -> C.bg
            }
            Row(
                Modifier.fillMaxSize().background(bg).padding(horizontal = 20.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = if (dir == SwipeToDismissBoxValue.EndToStart) Arrangement.End else Arrangement.Start,
            ) {
                if (dir == SwipeToDismissBoxValue.StartToEnd) {
                    val icon = when (view) {
                        "archive" -> Icons.Outlined.Unarchive
                        "trash" -> Icons.Outlined.RestoreFromTrash
                        else -> Icons.Outlined.Archive
                    }
                    val label = when (view) {
                        "archive" -> "Move to Inbox"
                        "trash" -> "Restore"
                        else -> "Archive"
                    }
                    Icon(icon, contentDescription = label, tint = C.success, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(8.dp))
                    Text(label, color = C.success, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold)
                } else if (dir == SwipeToDismissBoxValue.EndToStart) {
                    Text("Snooze", color = C.high, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.width(8.dp))
                    Icon(Icons.Outlined.Schedule, contentDescription = "Snooze", tint = C.high, modifier = Modifier.size(20.dp))
                }
            }
        },
        content = {
            MailRow(mail = mail, who = who, onClick = onClick)
        },
    )
}

@Composable
private fun MailRow(mail: Mail, who: String, onClick: () -> Unit) {
    val bg = if (mail.unread) C.surface else C.bg
    Row(
        Modifier
            .fillMaxWidth()
            .background(bg)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Box(Modifier.padding(top = 2.dp)) {
            SenderTile(name = mail.from.name, kind = mail.from.kind, size = 38.dp)
            if (mail.unread) {
                Box(
                    Modifier
                        .align(Alignment.TopEnd)
                        .size(8.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(C.accent)
                        .border(1.5.dp, bg, RoundedCornerShape(4.dp))
                )
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            // Top line: sender name + paperclip + star + time
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    who,
                    color = if (mail.unread) C.text else C.muted,
                    fontSize = 13.5.sp,
                    fontWeight = if (mail.unread) FontWeight.SemiBold else FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (mail.attachments.isNotEmpty()) {
                    Spacer(Modifier.width(5.dp))
                    Icon(Icons.Outlined.AttachFile, contentDescription = "Attachment", tint = C.muted, modifier = Modifier.size(14.dp))
                }
                if (mail.starred) {
                    Spacer(Modifier.width(4.dp))
                    Icon(Icons.Rounded.Star, contentDescription = "Starred", tint = C.high, modifier = Modifier.size(14.dp))
                }
                Spacer(Modifier.width(6.dp))
                Text(
                    shortTime(mail.updatedAt),
                    color = if (mail.unread) C.text else C.faint,
                    fontSize = 11.5.sp,
                    fontFamily = Mono,
                )
            }

            Spacer(Modifier.height(2.dp))

            // Subject
            Text(
                mail.subject.ifBlank { "(no subject)" },
                color = if (mail.unread) C.text else C.text.copy(alpha = 0.85f),
                fontSize = 14.5.sp,
                fontWeight = if (mail.unread) FontWeight.SemiBold else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )

            // AI summary or preview
            val gist = mail.gist.trim()
            if (gist.isNotEmpty() && gist != mail.subject) {
                Spacer(Modifier.height(2.dp))
                Text(
                    gist,
                    color = C.muted,
                    fontSize = 13.sp,
                    lineHeight = 18.sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            // Badges row: priority (urgent/high), Needs reply, ×n, labels
            val showPriority = mail.priority == "urgent" || mail.priority == "high"
            val hasBadges = showPriority || mail.waiting || mail.count > 1 || mail.labels.isNotEmpty()
            if (hasBadges) {
                Spacer(Modifier.height(6.dp))
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (showPriority) {
                        Pill(
                            text = priorityWord(mail.priority),
                            color = C.priority(mail.priority),
                            bg = C.prioritySoft(mail.priority),
                            border = C.priority(mail.priority).copy(alpha = 0.4f),
                        )
                    }
                    if (mail.waiting) {
                        Pill(
                            text = "Needs reply",
                            color = C.accent,
                            bg = C.accentSoft,
                            border = C.accent.copy(alpha = 0.45f),
                        )
                    }
                    if (mail.count > 1) {
                        Pill(text = "×${mail.count}", color = C.text, bg = C.surface2, border = C.line2)
                    }
                    mail.labels.take(3).forEach { lbl ->
                        Pill(text = lbl, color = C.muted, bg = C.bg, border = C.line)
                    }
                }
            }
        }
    }
}

@Composable
private fun InboxDrawer(
    model: AppModel,
    onPickView: (String) -> Unit,
    onPickLabel: (String) -> Unit,
    onPickMailbox: (String) -> Unit,
    onOpen: (Screen) -> Unit,
) {
    ModalDrawerSheet(
        drawerContainerColor = C.surface,
        drawerContentColor = C.text,
        modifier = Modifier.width(292.dp),
    ) {
        Column(
            Modifier
                .fillMaxHeight()
                .statusBarsPadding()
                .navigationBarsPadding()
                .verticalScroll(rememberScrollState())
                .padding(vertical = 12.dp)
        ) {
            Column(Modifier.padding(horizontal = 18.dp, vertical = 10.dp)) {
                Text("Ping Mail", fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = C.text)
                Spacer(Modifier.height(2.dp))
                Text(model.store.email.ifEmpty { model.store.server }, fontSize = 12.5.sp, color = C.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            HorizontalDivider(color = C.line, modifier = Modifier.padding(vertical = 8.dp))

            Kicker("Views", modifier = Modifier.padding(horizontal = 18.dp, vertical = 6.dp))
            for (v in MAIL_VIEWS) {
                val selected = model.activeView == v.id && model.activeLabel.isEmpty()
                val icon = viewIcon(v.id)
                val count = when (v.id) {
                    "inbox" -> model.counts.unread
                    "needs" -> model.counts.needs
                    "starred" -> model.counts.starred
                    "snoozed" -> model.counts.snoozed
                    else -> 0
                }
                DrawerRow(
                    label = v.label,
                    icon = icon,
                    count = count,
                    selected = selected,
                    onClick = { onPickView(v.id) },
                )
            }

            if (model.mailboxes.isNotEmpty()) {
                HorizontalDivider(color = C.line, modifier = Modifier.padding(vertical = 10.dp))
                Kicker("Agents", modifier = Modifier.padding(horizontal = 18.dp, vertical = 6.dp))
                for (box in model.mailboxes) {
                    DrawerRow(
                        label = box.display,
                        icon = Icons.Outlined.SmartToy,
                        count = model.counts.mailboxes[box.name] ?: 0,
                        selected = model.activeView == "mailbox" && model.activeMailbox == box.name,
                        onClick = { onPickMailbox(box.name) },
                    )
                }
            }

            if (model.labels.isNotEmpty()) {
                HorizontalDivider(color = C.line, modifier = Modifier.padding(vertical = 10.dp))
                Kicker("Labels", modifier = Modifier.padding(horizontal = 18.dp, vertical = 6.dp))
                for (lbl in model.labels) {
                    DrawerRow(
                        label = lbl.name,
                        icon = Icons.Outlined.Label,
                        count = if (lbl.unread > 0) lbl.unread else lbl.count,
                        selected = model.activeLabel == lbl.name,
                        onClick = { onPickLabel(lbl.name) },
                    )
                }
            }

            HorizontalDivider(color = C.line, modifier = Modifier.padding(vertical = 10.dp))
            DrawerRow("Watchers", Icons.Outlined.Radar, 0, false) { onOpen(Screen.Watchers) }
            DrawerRow("Senders", Icons.Outlined.PeopleOutline, 0, false) { onOpen(Screen.Senders) }
            DrawerRow("Settings", Icons.Outlined.Settings, 0, false) { onOpen(Screen.Settings) }
        }
    }
}

private fun viewIcon(id: String): ImageVector = when (id) {
    "needs" -> Icons.Outlined.NotificationsActive
    "starred" -> Icons.Outlined.StarOutline
    "snoozed" -> Icons.Outlined.Schedule
    "archive" -> Icons.Outlined.Archive
    "sent" -> Icons.Outlined.Send
    "trash" -> Icons.Outlined.DeleteOutline
    else -> Icons.Outlined.Inbox
}

@Composable
private fun DrawerRow(
    label: String,
    icon: ImageVector,
    count: Int,
    selected: Boolean,
    onClick: () -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 10.dp, vertical = 2.dp)
            .clip(SmallRadius)
            .background(if (selected) C.accentSoft else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = if (selected) C.accent else C.muted, modifier = Modifier.size(19.dp))
        Spacer(Modifier.width(12.dp))
        Text(
            label,
            color = if (selected) C.accent else C.text,
            fontSize = 14.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        if (count > 0) {
            Text(
                count.toString(),
                color = if (selected) C.accent else C.muted,
                fontSize = 12.sp,
                fontFamily = Mono,
            )
        }
    }
}
