package com.openvibes.smartmail.ui

import android.graphics.Bitmap
import androidx.compose.foundation.Image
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Archive
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.DeleteForever
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.MarkEmailUnread
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.RestoreFromTrash
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material.icons.outlined.Unarchive
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.AppModel
import com.openvibes.smartmail.Attachment
import com.openvibes.smartmail.Attachments
import com.openvibes.smartmail.Link
import com.openvibes.smartmail.Mail
import com.openvibes.smartmail.Store
import com.openvibes.smartmail.isoUtc
import com.openvibes.smartmail.longTime
import com.openvibes.smartmail.priorityWord
import com.openvibes.smartmail.shortTime
import com.openvibes.smartmail.size
import kotlinx.coroutines.launch

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MailScreen(model: AppModel, mailId: Long) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val data = model.threads[mailId]
    val mail = data?.mail

    var showSnooze by remember { mutableStateOf(false) }
    var showPriority by remember { mutableStateOf(false) }
    var showLabels by remember { mutableStateOf(false) }
    var replyText by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }

    DisposableEffect(mailId) {
        Store.openMail = mailId
        onDispose { if (Store.openMail == mailId) Store.openMail = 0L }
    }

    LaunchedEffect(mailId) {
        model.loadMail(mailId, markRead = true)
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(C.bg)
            .imePadding()
    ) {
        // Top action bar
        Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
            Row(
                Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { model.back() }) {
                    Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = C.text)
                }
                Spacer(Modifier.weight(1f))
                if (mail != null) {
                    if (mail.trashedAt != null) {
                        IconButton(onClick = { model.restoreMail(mail, fromDetail = true) }) {
                            Icon(Icons.Outlined.RestoreFromTrash, contentDescription = "Restore", tint = C.accent)
                        }
                        IconButton(onClick = { model.deleteForever(mail, fromDetail = true) }) {
                            Icon(Icons.Outlined.DeleteForever, contentDescription = "Delete forever", tint = C.urgent)
                        }
                    } else {
                        IconButton(onClick = { model.archiveMail(mail, archive = !mail.archived, fromDetail = true) }) {
                            Icon(
                                if (mail.archived) Icons.Outlined.Unarchive else Icons.Outlined.Archive,
                                contentDescription = if (mail.archived) "Unarchive" else "Archive",
                                tint = C.text,
                            )
                        }
                        IconButton(onClick = { model.starMail(mail) }) {
                            Icon(
                                if (mail.starred) Icons.Rounded.Star else Icons.Outlined.StarOutline,
                                contentDescription = if (mail.starred) "Unstar" else "Star",
                                tint = if (mail.starred) C.high else C.text,
                            )
                        }
                        IconButton(onClick = { showSnooze = true }) {
                            Icon(Icons.Outlined.Schedule, contentDescription = "Snooze", tint = if (mail.snoozedUntil != null) C.high else C.text)
                        }
                        IconButton(onClick = { model.markRead(mail, read = false, fromDetail = true) }) {
                            Icon(Icons.Outlined.MarkEmailUnread, contentDescription = "Mark unread", tint = C.text)
                        }
                        IconButton(onClick = { model.trashMail(mail, fromDetail = true) }) {
                            Icon(Icons.Outlined.DeleteOutline, contentDescription = "Trash", tint = C.muted)
                        }
                    }
                }
            }
            HorizontalDivider(color = C.line)
        }

        when {
            mail == null && model.loadingMail -> {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent)
                }
            }
            mail == null -> {
                ErrorBanner(model.mailError ?: "Couldn't load this mail", onRetry = { model.loadMail(mailId) })
            }
            else -> {
                Column(
                    Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = 16.dp, vertical = 16.dp)
                ) {
                    // Subject
                    Text(
                        mail.subject.ifBlank { "(no subject)" },
                        color = C.text,
                        fontSize = 20.sp,
                        lineHeight = 26.sp,
                        fontWeight = FontWeight.SemiBold,
                    )

                    Spacer(Modifier.height(10.dp))

                    // Priority (changeable) + status + labels
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        val pLabel = buildString {
                            append(priorityWord(mail.priority))
                            if (mail.prioritySource == "ai") append(" · AI")
                            else if (mail.prioritySource == "rule") append(" · rule")
                        }
                        Pill(
                            text = pLabel,
                            color = C.priority(mail.priority),
                            bg = C.prioritySoft(mail.priority),
                            border = C.priority(mail.priority).copy(alpha = 0.45f),
                            modifier = Modifier.clickable { showPriority = true },
                        )
                        if (mail.waiting) {
                            Pill("Needs reply", color = C.accent, bg = C.accentSoft, border = C.accent.copy(alpha = 0.5f))
                        } else if (mail.needsReply && mail.replied) {
                            Pill("Replied", color = C.success, bg = Color(0xFF15281C), border = C.success.copy(alpha = 0.4f))
                        }
                        if (mail.count > 1) {
                            Pill("×${mail.count} folded", color = C.text, bg = C.surface2, border = C.line2)
                        }
                        if (mail.snoozedUntil != null) {
                            Pill(
                                "Snoozed · ${shortTime(mail.snoozedUntil)}",
                                color = C.high,
                                bg = C.highSoft,
                                border = C.high.copy(alpha = 0.4f),
                                modifier = Modifier.clickable { showSnooze = true },
                            )
                        }
                        for (lbl in mail.labels) {
                            Pill(
                                text = "#$lbl",
                                color = C.muted,
                                bg = C.surface,
                                border = C.line2,
                                modifier = Modifier.clickable { showLabels = true },
                            )
                        }
                        Row(
                            Modifier
                                .clip(RoundedCornerShape(4.dp))
                                .background(C.surface)
                                .border(1.dp, C.line, RoundedCornerShape(4.dp))
                                .clickable { showLabels = true }
                                .padding(horizontal = 6.dp, vertical = 2.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Outlined.Add, contentDescription = "Edit labels", tint = C.muted, modifier = Modifier.size(12.dp))
                            Spacer(Modifier.width(2.dp))
                            Text("Label", color = C.muted, fontSize = 11.sp)
                        }
                    }

                    Spacer(Modifier.height(14.dp))

                    // Sender row
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        SenderTile(name = mail.from.name, kind = mail.from.kind, size = 38.dp)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(mail.from.name, color = C.text, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                if (mail.from.kind.isNotEmpty()) {
                                    Spacer(Modifier.width(6.dp))
                                    Text(mail.from.kind, color = C.faint, fontSize = 11.5.sp, fontFamily = Mono)
                                }
                            }
                            Text(
                                buildString {
                                    if (mail.toMailbox != null) append("to ${model.mailboxTitle(mail.toMailbox)} · ")
                                    append(longTime(mail.updatedAt))
                                },
                                color = C.muted, fontSize = 12.sp,
                            )
                        }
                    }

                    // The agent mailbox this thread belongs to
                    mail.mailbox?.let { box ->
                        Spacer(Modifier.height(12.dp))
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .clip(SmallRadius)
                                .background(C.accentSoft)
                                .border(1.dp, C.accent.copy(alpha = 0.4f), SmallRadius)
                                .clickable { model.selectMailbox(box) }
                                .padding(horizontal = 12.dp, vertical = 9.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Outlined.SmartToy, contentDescription = null, tint = C.accent, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(8.dp))
                            Text("Conversation with ${model.mailboxTitle(box)}", color = C.text, fontSize = 13.sp, modifier = Modifier.weight(1f))
                            Text("$box@agents", color = C.muted, fontSize = 11.5.sp, fontFamily = Mono)
                        }
                    }

                    // AI summary box
                    val aiSummary = mail.ai?.summary?.takeIf { it.isNotBlank() }
                    if (aiSummary != null) {
                        Spacer(Modifier.height(14.dp))
                        Column(
                            Modifier
                                .fillMaxWidth()
                                .clip(SmallRadius)
                                .background(C.surface)
                                .border(1.dp, C.accent.copy(alpha = 0.35f), SmallRadius)
                                .padding(12.dp)
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Outlined.AutoAwesome, contentDescription = null, tint = C.accent, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(6.dp))
                                Kicker("Summary · local model", color = C.accent)
                            }
                            Spacer(Modifier.height(6.dp))
                            Text(aiSummary, color = C.text, fontSize = 14.sp, lineHeight = 20.sp)
                        }
                    }

                    Spacer(Modifier.height(16.dp))
                    HorizontalDivider(color = C.line)
                    Spacer(Modifier.height(16.dp))

                    // Markdown body
                    if (mail.body.isNotBlank()) {
                        MarkdownView(mail.body)
                    } else if (mail.preview.isNotBlank()) {
                        Text(mail.preview, color = C.text, fontSize = 15.sp, lineHeight = 22.sp)
                    }

                    // Links
                    if (mail.links.isNotEmpty()) {
                        Spacer(Modifier.height(18.dp))
                        LinksSection(mail.links)
                    }

                    // Attachments
                    if (mail.attachments.isNotEmpty()) {
                        Spacer(Modifier.height(18.dp))
                        AttachmentsSection(model, mail.attachments)
                    }

                    // Thread (other messages in the same thread, oldest first)
                    val others = data.thread.filter { it.id != mail.id }
                    if (others.isNotEmpty()) {
                        Spacer(Modifier.height(22.dp))
                        HorizontalDivider(color = C.line)
                        Spacer(Modifier.height(14.dp))
                        Kicker("Thread · ${data.thread.size} messages")
                        Spacer(Modifier.height(10.dp))
                        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            for (msg in others) {
                                ThreadMessageCard(msg, onOpen = { if (msg.from.kind != "user") model.openMail(msg.id) })
                            }
                        }
                    }

                    // Reply / Choices area when needs_reply (or already replied to a needs_reply mail)
                    if (mail.needsReply) {
                        Spacer(Modifier.height(22.dp))
                        ReplyPanel(
                            mail = mail,
                            text = replyText,
                            sending = sending,
                            onTextChange = { replyText = it },
                            onChoice = { c ->
                                if (sending) return@ReplyPanel
                                sending = true
                                scope.launch {
                                    model.replyTo(mail, choice = c)
                                    sending = false
                                }
                            },
                            onSend = {
                                val clean = replyText.trim()
                                if (sending || clean.isEmpty()) return@ReplyPanel
                                sending = true
                                scope.launch {
                                    if (model.replyTo(mail, text = clean)) replyText = ""
                                    sending = false
                                }
                            },
                        )
                    }

                    Spacer(Modifier.height(24.dp))
                }

                // Bottom quick-reply bar for normal (non-needs_reply) mails; in a mailbox thread it writes to the agent
                val agent = mail.mailbox?.takeIf { model.hasMailbox(it) }?.let { model.mailboxTitle(it) }
                if (!mail.needsReply && (mail.from.kind != "user" || agent != null) && mail.trashedAt == null) {
                    Column(Modifier.fillMaxWidth().background(C.surface).navigationBarsPadding()) {
                        HorizontalDivider(color = C.line)
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            OutlinedTextField(
                                value = replyText,
                                onValueChange = { replyText = it },
                                placeholder = { Text(if (agent != null) "Write to $agent…" else "Reply to ${mail.from.name}…", color = C.faint, fontSize = 14.sp) },
                                maxLines = 4,
                                colors = fieldColors(),
                                shape = SmallRadius,
                                modifier = Modifier.weight(1f),
                            )
                            Spacer(Modifier.width(8.dp))
                            IconButton(
                                enabled = !sending && replyText.isNotBlank(),
                                onClick = {
                                    val clean = replyText.trim()
                                    if (clean.isEmpty()) return@IconButton
                                    sending = true
                                    scope.launch {
                                        if (model.replyTo(mail, text = clean)) replyText = ""
                                        sending = false
                                    }
                                },
                            ) {
                                if (sending) {
                                    CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent, modifier = Modifier.size(18.dp))
                                } else {
                                    Icon(
                                        Icons.AutoMirrored.Rounded.Send,
                                        contentDescription = "Send reply",
                                        tint = if (replyText.isNotBlank()) C.accent else C.faint,
                                    )
                                }
                            }
                        }
                    }
                } else {
                    Spacer(Modifier.navigationBarsPadding())
                }
            }
        }
    }

    if (showSnooze && mail != null) {
        SnoozeSheet(
            isSnoozed = mail.snoozedUntil != null,
            onPick = { opt -> model.snoozeMail(mail, isoUtc(opt.until), opt.label, fromDetail = true) },
            onUnsnooze = { model.snoozeMail(mail, null, fromDetail = false) },
            onDismiss = { showSnooze = false },
        )
    }
    if (showPriority && mail != null) {
        PrioritySheet(
            current = mail.priority,
            onPick = { p -> model.setPriority(mail, p) },
            onDismiss = { showPriority = false },
        )
    }
    if (showLabels && mail != null) {
        LabelsSheet(
            current = mail.labels,
            known = model.labels,
            onSave = { next -> model.setLabels(mail, next) },
            onDismiss = { showLabels = false },
        )
    }
}

@Composable
private fun LinksSection(links: List<Link>) {
    val context = LocalContext.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Kicker("Links")
        for (link in links) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .clip(SmallRadius)
                    .background(C.surface)
                    .border(1.dp, C.line, SmallRadius)
                    .clickable { openWeb(context, link.url) }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(link.label, color = C.accent, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(link.url, color = C.faint, fontSize = 11.5.sp, fontFamily = Mono, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                Spacer(Modifier.width(8.dp))
                Icon(Icons.Outlined.OpenInNew, contentDescription = "Open link", tint = C.muted, modifier = Modifier.size(16.dp))
            }
        }
    }
}

@Composable
private fun AttachmentsSection(model: AppModel, attachments: List<Attachment>) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val api = model.api()
    var busyId by remember { mutableStateOf<Long?>(null) }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Kicker("Attachments · ${attachments.size}")
        for (att in attachments) {
            if (att.isImage && api != null) {
                var bmp by remember(att.id) { mutableStateOf<Bitmap?>(null) }
                var failed by remember(att.id) { mutableStateOf(false) }
                LaunchedEffect(att.id) {
                    val decoded = Attachments.loadBitmap(api, att)
                    bmp = decoded
                    failed = decoded == null
                }
                Column(
                    Modifier
                        .fillMaxWidth()
                        .clip(CardRadius)
                        .background(C.surface)
                        .border(1.dp, C.line, CardRadius)
                ) {
                    if (bmp != null) {
                        Image(
                            bitmap = bmp!!.asImageBitmap(),
                            contentDescription = att.name,
                            contentScale = ContentScale.FillWidth,
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 320.dp)
                                .clickable {
                                    if (busyId != null) return@clickable
                                    busyId = att.id
                                    scope.launch {
                                        try {
                                            val f = Attachments.fetchToCache(context, api, att)
                                            Attachments.open(context, f, att.type, att.name)
                                        } catch (e: Exception) {
                                            model.say(e.message ?: "Couldn't open attachment")
                                        } finally {
                                            busyId = null
                                        }
                                    }
                                },
                        )
                    } else if (!failed) {
                        Box(Modifier.fillMaxWidth().height(120.dp), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent, modifier = Modifier.size(20.dp))
                        }
                    }
                    AttachmentRow(
                        att = att,
                        busy = busyId == att.id,
                        onOpen = {
                            if (busyId != null) return@AttachmentRow
                            busyId = att.id
                            scope.launch {
                                try {
                                    val f = Attachments.fetchToCache(context, api, att)
                                    Attachments.open(context, f, att.type, att.name)
                                } catch (e: Exception) {
                                    model.say(e.message ?: "Couldn't open attachment")
                                } finally {
                                    busyId = null
                                }
                            }
                        },
                        onShare = {
                            if (busyId != null) return@AttachmentRow
                            busyId = att.id
                            scope.launch {
                                try {
                                    val f = Attachments.fetchToCache(context, api, att)
                                    Attachments.share(context, f, att.type, att.name)
                                } catch (e: Exception) {
                                    model.say(e.message ?: "Couldn't share attachment")
                                } finally {
                                    busyId = null
                                }
                            }
                        },
                        bordered = false,
                    )
                }
            } else {
                AttachmentRow(
                    att = att,
                    busy = busyId == att.id,
                    onOpen = {
                        if (api == null || busyId != null) return@AttachmentRow
                        busyId = att.id
                        scope.launch {
                            try {
                                val f = Attachments.fetchToCache(context, api, att)
                                Attachments.open(context, f, att.type, att.name)
                            } catch (e: Exception) {
                                model.say(e.message ?: "Couldn't open attachment")
                            } finally {
                                busyId = null
                            }
                        }
                    },
                    onShare = {
                        if (api == null || busyId != null) return@AttachmentRow
                        busyId = att.id
                        scope.launch {
                            try {
                                val f = Attachments.fetchToCache(context, api, att)
                                Attachments.share(context, f, att.type, att.name)
                            } catch (e: Exception) {
                                model.say(e.message ?: "Couldn't share attachment")
                            } finally {
                                busyId = null
                            }
                        }
                    },
                    bordered = true,
                )
            }
        }
    }
}

@Composable
private fun AttachmentRow(
    att: Attachment,
    busy: Boolean,
    onOpen: () -> Unit,
    onShare: () -> Unit,
    bordered: Boolean,
) {
    val mod = if (bordered) {
        Modifier.fillMaxWidth().clip(SmallRadius).background(C.surface).border(1.dp, C.line, SmallRadius)
    } else {
        Modifier.fillMaxWidth()
    }
    Row(
        mod.clickable(onClick = onOpen).padding(start = 12.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Outlined.AttachFile, contentDescription = null, tint = C.muted, modifier = Modifier.size(17.dp))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(att.name.ifBlank { "attachment" }, color = C.text, fontSize = 13.5.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text("${att.type.ifBlank { "file" }} · ${size(att.size)}", color = C.muted, fontSize = 11.5.sp, fontFamily = Mono)
        }
        if (busy) {
            CircularProgressIndicator(strokeWidth = 2.dp, color = C.accent, modifier = Modifier.padding(12.dp).size(16.dp))
        } else {
            IconButton(onClick = onShare) {
                Icon(Icons.Outlined.Share, contentDescription = "Share attachment", tint = C.muted, modifier = Modifier.size(18.dp))
            }
        }
    }
}

@Composable
private fun ThreadMessageCard(msg: Mail, onOpen: () -> Unit) {
    val isUser = msg.from.kind == "user"
    Column(
        Modifier
            .fillMaxWidth()
            .clip(CardRadius)
            .background(if (isUser) C.accentSoft else C.surface)
            .border(1.dp, if (isUser) C.accent.copy(alpha = 0.35f) else C.line, CardRadius)
            .clickable(enabled = !isUser, onClick = onOpen)
            .padding(12.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            SenderTile(name = if (isUser) "You" else msg.from.name, kind = msg.from.kind, size = 26.dp)
            Spacer(Modifier.width(8.dp))
            Text(
                if (isUser) "You" else msg.from.name,
                color = if (isUser) C.accent else C.text,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(shortTime(msg.createdAt), color = C.faint, fontSize = 11.sp, fontFamily = Mono)
        }
        Spacer(Modifier.height(8.dp))
        if (msg.body.isNotBlank()) {
            MarkdownView(msg.body)
        } else {
            Text(msg.preview, color = C.text, fontSize = 14.sp)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ReplyPanel(
    mail: Mail,
    text: String,
    sending: Boolean,
    onTextChange: (String) -> Unit,
    onChoice: (String) -> Unit,
    onSend: () -> Unit,
) {
    Column(
        Modifier
            .fillMaxWidth()
            .clip(CardRadius)
            .background(C.surface)
            .border(1.dp, if (mail.waiting) C.accent.copy(alpha = 0.45f) else C.line, CardRadius)
            .padding(14.dp)
    ) {
        Kicker(
            if (mail.waiting) "Waiting for your reply" else "Reply again",
            color = if (mail.waiting) C.accent else C.muted,
        )
        if (mail.choices.isNotEmpty() && mail.waiting) {
            Spacer(Modifier.height(10.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                for (choice in mail.choices) {
                    OutlinedButton(
                        onClick = { onChoice(choice) },
                        enabled = !sending,
                        shape = SmallRadius,
                        border = androidx.compose.foundation.BorderStroke(1.dp, SolidColor(C.accent)),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = C.accent),
                    ) {
                        Text(choice, fontWeight = FontWeight.SemiBold, fontSize = 13.5.sp)
                    }
                }
            }
        }
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(
            value = text,
            onValueChange = onTextChange,
            placeholder = { Text("Write an answer for ${mail.from.name}…", color = C.faint, fontSize = 14.sp) },
            minLines = 2,
            maxLines = 6,
            colors = fieldColors(),
            shape = SmallRadius,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(10.dp))
        Button(
            onClick = onSend,
            enabled = !sending && text.isNotBlank(),
            shape = SmallRadius,
            colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
            modifier = Modifier.align(Alignment.End),
        ) {
            if (sending) {
                CircularProgressIndicator(strokeWidth = 2.dp, color = C.accentInk, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(8.dp))
            }
            Text("Send reply", fontWeight = FontWeight.SemiBold)
        }
    }
}
