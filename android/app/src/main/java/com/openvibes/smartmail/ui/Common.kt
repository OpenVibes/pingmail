package com.openvibes.smartmail.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Radar
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.Label
import com.openvibes.smartmail.Md
import com.openvibes.smartmail.MdBlock
import com.openvibes.smartmail.MdColors
import com.openvibes.smartmail.PRIORITIES
import com.openvibes.smartmail.SnoozeOption
import com.openvibes.smartmail.annotate
import com.openvibes.smartmail.initial
import com.openvibes.smartmail.priorityWord
import com.openvibes.smartmail.snoozeOptions
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

val SmallRadius = RoundedCornerShape(6.dp)
val CardRadius = RoundedCornerShape(8.dp)

@Composable
fun fieldColors() = OutlinedTextFieldDefaults.colors(
    focusedBorderColor = C.accent,
    unfocusedBorderColor = C.line2,
    focusedContainerColor = C.surface,
    unfocusedContainerColor = C.surface,
    focusedTextColor = C.text,
    unfocusedTextColor = C.text,
    focusedLabelColor = C.accent,
    unfocusedLabelColor = C.muted,
    cursorColor = C.accent,
)

@Composable
fun switchColors() = SwitchDefaults.colors(
    checkedThumbColor = C.accentInk,
    checkedTrackColor = C.accent,
    uncheckedThumbColor = C.muted,
    uncheckedTrackColor = C.surface2,
    uncheckedBorderColor = C.line2,
)

@Composable
fun Kicker(text: String, modifier: Modifier = Modifier, color: Color = C.muted) {
    Text(
        text.uppercase(),
        fontFamily = Mono,
        fontSize = 10.5.sp,
        letterSpacing = 0.9.sp,
        color = color,
        modifier = modifier,
    )
}

@Composable
fun Pill(
    text: String,
    color: Color = C.muted,
    bg: Color = C.surface2,
    border: Color = C.line,
    modifier: Modifier = Modifier,
) {
    Text(
        text = text,
        color = color,
        fontSize = 11.sp,
        fontWeight = FontWeight.Medium,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = modifier
            .clip(RoundedCornerShape(4.dp))
            .background(bg)
            .border(1.dp, border, RoundedCornerShape(4.dp))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    )
}

private val TILE_TINTS = listOf(
    Color(0xFF152A29) to Color(0xFF22C7B8),
    Color(0xFF18262E) to Color(0xFF79B8E6),
    Color(0xFF232217) to Color(0xFFF2B84B),
    Color(0xFF1A281D) to Color(0xFF7BD88F),
    Color(0xFF271B24) to Color(0xFFD89BC6),
    Color(0xFF261C18) to Color(0xFFE59872),
)

@Composable
fun SenderTile(
    name: String,
    kind: String,
    emoji: String = "",
    size: Dp = 36.dp,
    modifier: Modifier = Modifier,
) {
    val pair = when (kind) {
        "user" -> Color(0xFF142B29) to C.accent
        "system" -> C.surface2 to C.muted
        else -> {
            val idx = (name.hashCode() and 0x7FFFFFFF) % TILE_TINTS.size
            TILE_TINTS[idx]
        }
    }
    Box(
        modifier
            .size(size)
            .clip(SmallRadius)
            .background(pair.first)
            .border(1.dp, C.line, SmallRadius),
        contentAlignment = Alignment.Center,
    ) {
        if (emoji.isNotBlank()) {
            Text(emoji, fontSize = (size.value * 0.48f).sp)
        } else {
            Text(
                initial(name),
                color = pair.second,
                fontSize = (size.value * 0.42f).sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
    }
}

@Composable
fun ErrorBanner(message: String, modifier: Modifier = Modifier, onRetry: (() -> Unit)? = null) {
    Row(
        modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 8.dp)
            .clip(SmallRadius)
            .background(C.urgentSoft)
            .border(1.dp, C.urgent.copy(alpha = 0.35f), SmallRadius)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(message, color = C.text, fontSize = 13.sp, modifier = Modifier.weight(1f))
        if (onRetry != null) {
            TextButton(onClick = onRetry) {
                Text("Retry", color = C.urgent, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
fun EmptyState(title: String, detail: String = "", modifier: Modifier = Modifier) {
    Column(
        modifier.fillMaxWidth().padding(horizontal = 28.dp, vertical = 48.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(title, color = C.text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
        if (detail.isNotEmpty()) {
            Spacer(Modifier.height(6.dp))
            Text(detail, color = C.muted, fontSize = 13.5.sp)
        }
    }
}

/** Flat bottom navigation bar shared by Inbox, Watchers and Settings. */
@Composable
fun BottomNav(
    active: String,
    needsCount: Int,
    onInbox: () -> Unit,
    onWatchers: () -> Unit,
    onSettings: () -> Unit,
) {
    Column(Modifier.fillMaxWidth().background(C.surface)) {
        HorizontalDivider(color = C.line)
        Row(
            Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .padding(horizontal = 8.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.SpaceEvenly,
        ) {
            NavItem("Inbox", Icons.Outlined.Inbox, active == "inbox", badge = needsCount, onClick = onInbox, modifier = Modifier.weight(1f))
            NavItem("Watchers", Icons.Outlined.Radar, active == "watchers", onClick = onWatchers, modifier = Modifier.weight(1f))
            NavItem("Settings", Icons.Outlined.Settings, active == "settings", onClick = onSettings, modifier = Modifier.weight(1f))
        }
    }
}

@Composable
private fun NavItem(
    label: String,
    icon: ImageVector,
    selected: Boolean,
    badge: Int = 0,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val tint = if (selected) C.accent else C.muted
    Row(
        modifier
            .clip(SmallRadius)
            .clickable(onClick = onClick)
            .padding(vertical = 8.dp, horizontal = 8.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = label, tint = tint, modifier = Modifier.size(19.dp))
        Spacer(Modifier.width(6.dp))
        Text(
            label,
            color = tint,
            fontSize = 13.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
        )
        if (badge > 0) {
            Spacer(Modifier.width(5.dp))
            Text(
                badge.toString(),
                color = C.accentInk,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier
                    .clip(RoundedCornerShape(4.dp))
                    .background(C.accent)
                    .padding(horizontal = 5.dp, vertical = 1.dp),
            )
        }
    }
}

/** Markdown renderer using Md.blocks + Compose AnnotatedString (no HTML). */
@Composable
fun MarkdownView(text: String, modifier: Modifier = Modifier, color: Color = C.text) {
    val blocks = remember(text) { Md.blocks(text) }
    val colors = remember(color) { MdColors(text = color, link = C.accent, codeBg = C.surface2, codeText = C.text) }
    SelectionContainer(modifier) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            for (b in blocks) {
                when (b) {
                    is MdBlock.Heading -> {
                        val size = when (b.level) {
                            1 -> 20.sp
                            2 -> 18.sp
                            3 -> 16.sp
                            else -> 15.sp
                        }
                        Text(
                            annotate(b.runs, colors),
                            color = C.text,
                            fontSize = size,
                            lineHeight = (size.value + 6f).sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(top = 4.dp),
                        )
                    }
                    is MdBlock.Para -> Text(
                        annotate(b.runs, colors),
                        color = color,
                        fontSize = 15.sp,
                        lineHeight = 22.sp,
                    )
                    is MdBlock.Item -> Row(Modifier.padding(start = (b.depth * 14).dp)) {
                        Text(
                            b.mark,
                            color = C.muted,
                            fontSize = 14.5.sp,
                            lineHeight = 22.sp,
                            modifier = Modifier.width(if (b.mark.length > 1) 26.dp else 18.dp),
                        )
                        Text(
                            annotate(b.runs, colors),
                            color = color,
                            fontSize = 15.sp,
                            lineHeight = 22.sp,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    is MdBlock.Quote -> Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(SmallRadius)
                            .background(C.surface)
                            .border(1.dp, C.line, SmallRadius)
                            .padding(horizontal = 12.dp, vertical = 9.dp)
                    ) {
                        Box(Modifier.width(2.dp).height(18.dp).background(C.accent))
                        Spacer(Modifier.width(10.dp))
                        Text(
                            annotate(b.runs, colors),
                            color = C.muted,
                            fontSize = 14.5.sp,
                            lineHeight = 21.sp,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    is MdBlock.Code -> Column(
                        Modifier
                            .fillMaxWidth()
                            .clip(SmallRadius)
                            .background(C.surface)
                            .border(1.dp, C.line, SmallRadius)
                    ) {
                        if (b.lang.isNotEmpty()) {
                            Text(
                                b.lang,
                                fontFamily = Mono,
                                fontSize = 10.5.sp,
                                color = C.faint,
                                modifier = Modifier.padding(start = 10.dp, top = 6.dp),
                            )
                        }
                        Box(Modifier.horizontalScroll(rememberScrollState()).padding(10.dp)) {
                            Text(
                                b.text,
                                fontFamily = Mono,
                                fontSize = 12.5.sp,
                                lineHeight = 18.sp,
                                color = C.text,
                            )
                        }
                    }
                    is MdBlock.Table -> Box(
                        Modifier
                            .fillMaxWidth()
                            .clip(SmallRadius)
                            .background(C.surface)
                            .border(1.dp, C.line, SmallRadius)
                            .horizontalScroll(rememberScrollState())
                            .padding(10.dp)
                    ) {
                        Text(b.text, fontFamily = Mono, fontSize = 12.sp, lineHeight = 18.sp, color = C.text)
                    }
                    MdBlock.Rule -> HorizontalDivider(color = C.line2, modifier = Modifier.padding(vertical = 4.dp))
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SnoozeSheet(
    isSnoozed: Boolean = false,
    onPick: (SnoozeOption) -> Unit,
    onUnsnooze: (() -> Unit)? = null,
    onDismiss: () -> Unit,
) {
    val options = remember { snoozeOptions() }
    val fmt = remember { DateTimeFormatter.ofPattern("EEE, HH:mm", Locale.ENGLISH) }
    val zone = remember { ZoneId.systemDefault() }
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = C.surface,
        contentColor = C.text,
        shape = RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp),
    ) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(bottom = 16.dp)) {
            Kicker("Snooze until", modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
            for (opt in options) {
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable { onPick(opt); onDismiss() }
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(opt.label, color = C.text, fontSize = 15.sp, modifier = Modifier.weight(1f))
                    Text(opt.until.atZone(zone).format(fmt), color = C.muted, fontSize = 13.sp, fontFamily = Mono)
                }
            }
            if (isSnoozed && onUnsnooze != null) {
                HorizontalDivider(color = C.line, modifier = Modifier.padding(vertical = 4.dp))
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable { onUnsnooze(); onDismiss() }
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                ) {
                    Text("Unsnooze (return to Inbox)", color = C.accent, fontSize = 15.sp, fontWeight = FontWeight.Medium)
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PrioritySheet(
    current: String,
    onPick: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = C.surface,
        contentColor = C.text,
        shape = RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp),
    ) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(bottom = 16.dp)) {
            Kicker("Priority", modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
            for (p in PRIORITIES) {
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable { onPick(p); onDismiss() }
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(Modifier.size(8.dp).clip(RoundedCornerShape(2.dp)).background(C.priority(p)))
                    Spacer(Modifier.width(12.dp))
                    Text(priorityWord(p), color = C.text, fontSize = 15.sp, modifier = Modifier.weight(1f))
                    if (p == current) {
                        Icon(Icons.Rounded.Check, contentDescription = "Selected", tint = C.accent, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun LabelsSheet(
    current: List<String>,
    known: List<Label>,
    onSave: (List<String>) -> Unit,
    onDismiss: () -> Unit,
) {
    val selected = remember(current) { mutableStateListOf<String>().apply { addAll(current) } }
    var draft by remember { mutableStateOf("") }
    val allNames = remember(known, selected.size) {
        (known.map { it.name } + selected).distinct().sorted()
    }
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = C.surface,
        contentColor = C.text,
        shape = RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp),
    ) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 20.dp, vertical = 8.dp)) {
            Kicker("Labels")
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = draft,
                    onValueChange = { draft = it },
                    placeholder = { Text("Add a label", color = C.faint, fontSize = 14.sp) },
                    singleLine = true,
                    colors = fieldColors(),
                    shape = SmallRadius,
                    modifier = Modifier.weight(1f),
                )
                Spacer(Modifier.width(8.dp))
                IconButton(
                    onClick = {
                        val clean = draft.trim().lowercase().replace(Regex("\\s+"), "-")
                        if (clean.isNotEmpty() && clean !in selected) selected += clean
                        draft = ""
                    }
                ) {
                    Icon(Icons.Rounded.Add, contentDescription = "Add label", tint = C.accent)
                }
            }
            Spacer(Modifier.height(12.dp))
            if (allNames.isEmpty()) {
                Text("No labels yet.", color = C.muted, fontSize = 13.5.sp)
            } else {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (name in allNames) {
                        val on = name in selected
                        Pill(
                            text = "#$name",
                            color = if (on) C.accent else C.muted,
                            bg = if (on) C.accentSoft else C.surface2,
                            border = if (on) C.accent.copy(alpha = 0.5f) else C.line2,
                            modifier = Modifier.clickable {
                                if (on) selected.remove(name) else selected.add(name)
                            },
                        )
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
            Button(
                onClick = { onSave(selected.toList()); onDismiss() },
                shape = SmallRadius,
                colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Save labels", fontWeight = FontWeight.SemiBold)
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

fun openWeb(context: Context, url: String) {
    val clean = url.trim()
    if (!clean.startsWith("http://", true) && !clean.startsWith("https://", true)) return
    try {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(clean)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: Exception) {
    }
}
