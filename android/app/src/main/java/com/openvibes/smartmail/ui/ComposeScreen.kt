package com.openvibes.smartmail.ui

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.AppModel
import com.openvibes.smartmail.OutFile
import com.openvibes.smartmail.size
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val MAX_FILES = 10
private const val MAX_FILE_BYTES = 20L shl 20

/** A file picked on the phone; read into memory only when sending. */
private class Picked(val uri: Uri, val name: String, val type: String, val size: Long)

private fun describe(context: Context, uri: Uri): Picked {
    var name = "file"
    var bytes = -1L
    context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
        if (c.moveToFirst()) {
            name = c.getString(0) ?: name
            if (!c.isNull(1)) bytes = c.getLong(1)
        }
    }
    return Picked(uri, name, context.contentResolver.getType(uri) ?: "application/octet-stream", bytes)
}

/** Write to an agent: To (one of your agent mailboxes), subject, body, files. */
@Composable
fun ComposeScreen(model: AppModel, to: String) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var target by remember { mutableStateOf(to) }
    var subject by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var picking by remember { mutableStateOf(false) }
    var sending by remember { mutableStateOf(false) }
    val files = remember { mutableStateListOf<Picked>() }

    LaunchedEffect(model.mailboxes) {
        if (model.mailboxes.none { it.name == target }) target = model.mailboxes.firstOrNull()?.name.orEmpty()
    }

    val pickFiles = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        for (u in uris) {
            if (files.size >= MAX_FILES) { model.say("At most $MAX_FILES files"); break }
            val p = describe(context, u)
            if (p.size > MAX_FILE_BYTES) model.say("${p.name} is too big to send from the phone")
            else files += p
        }
    }

    fun send() {
        if (sending || target.isEmpty() || subject.isBlank()) return
        sending = true
        scope.launch {
            val out = try {
                withContext(Dispatchers.IO) {
                    files.map { f ->
                        val bytes = context.contentResolver.openInputStream(f.uri)?.use { it.readBytes() } ?: ByteArray(0)
                        OutFile(f.name, f.type, bytes)
                    }
                }
            } catch (e: Exception) {
                model.say("Couldn't read a file: ${e.message ?: "unknown error"}")
                sending = false
                return@launch
            }
            model.sendTo(target, subject, body, out)
            sending = false
        }
    }

    Column(Modifier.fillMaxSize().background(C.bg).imePadding()) {
        Column(Modifier.fillMaxWidth().background(C.surface).statusBarsPadding()) {
            Row(
                Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { model.back() }) {
                    Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = C.text)
                }
                Text("Write to an agent", color = C.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Button(
                    onClick = { send() },
                    enabled = !sending && target.isNotEmpty() && subject.isNotBlank(),
                    shape = SmallRadius,
                    colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
                    modifier = Modifier.padding(end = 8.dp),
                ) {
                    if (sending) {
                        CircularProgressIndicator(strokeWidth = 2.dp, color = C.accentInk, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(8.dp))
                    }
                    Text("Send", fontWeight = FontWeight.SemiBold)
                }
            }
            HorizontalDivider(color = C.line)
        }

        if (model.mailboxes.isEmpty()) {
            EmptyState(
                "No agent mailboxes yet",
                "An agent opens one with the MCP tool open_mailbox, or you make one in the web app under Settings → Mailboxes.",
            )
            return@Column
        }

        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(16.dp)
                .navigationBarsPadding()
        ) {
            Kicker("To")
            Spacer(Modifier.height(6.dp))
            Box {
                val box = model.mailboxes.firstOrNull { it.name == target }
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(SmallRadius)
                        .background(C.surface)
                        .border(1.dp, C.line2, SmallRadius)
                        .clickable { picking = true }
                        .padding(horizontal = 12.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.SmartToy, contentDescription = null, tint = C.accent, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(box?.display ?: "Pick an agent", color = C.text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
                        if (box != null) Text(box.address, color = C.muted, fontSize = 12.sp, fontFamily = Mono)
                    }
                    Icon(Icons.Outlined.ExpandMore, contentDescription = "Choose", tint = C.muted)
                }
                DropdownMenu(expanded = picking, onDismissRequest = { picking = false }, modifier = Modifier.background(C.surface2)) {
                    for (b in model.mailboxes) {
                        DropdownMenuItem(
                            text = {
                                Column {
                                    Text(b.display, color = C.text, fontSize = 14.sp)
                                    Text(b.address, color = C.muted, fontSize = 12.sp, fontFamily = Mono)
                                }
                            },
                            onClick = { target = b.name; picking = false },
                        )
                    }
                }
            }

            Spacer(Modifier.height(16.dp))
            Kicker("Subject")
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(
                value = subject,
                onValueChange = { subject = it.take(200) },
                placeholder = { Text("What it's about", color = C.faint, fontSize = 14.sp) },
                singleLine = true,
                colors = fieldColors(),
                shape = SmallRadius,
                modifier = Modifier.fillMaxWidth(),
            )

            Spacer(Modifier.height(16.dp))
            Kicker("Message")
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(
                value = body,
                onValueChange = { body = it },
                placeholder = { Text("Write your instructions. Markdown works.", color = C.faint, fontSize = 14.sp) },
                minLines = 8,
                colors = fieldColors(),
                shape = SmallRadius,
                modifier = Modifier.fillMaxWidth().heightIn(min = 180.dp),
            )

            Spacer(Modifier.height(14.dp))
            OutlinedButton(
                onClick = { pickFiles.launch(arrayOf("*/*")) },
                enabled = !sending && files.size < MAX_FILES,
                shape = SmallRadius,
                border = androidx.compose.foundation.BorderStroke(1.dp, C.line2),
            ) {
                Icon(Icons.Outlined.AttachFile, contentDescription = null, tint = C.text, modifier = Modifier.size(17.dp))
                Spacer(Modifier.width(6.dp))
                Text("Attach a file", color = C.text, fontSize = 13.5.sp)
            }
            for (f in files.toList()) {
                Spacer(Modifier.height(8.dp))
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(SmallRadius)
                        .background(C.surface)
                        .border(1.dp, C.line, SmallRadius)
                        .padding(start = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.Description, contentDescription = null, tint = C.muted, modifier = Modifier.size(17.dp))
                    Spacer(Modifier.width(8.dp))
                    Text(f.name, color = C.text, fontSize = 13.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    if (f.size >= 0) Text(size(f.size), color = C.muted, fontSize = 12.sp, fontFamily = Mono)
                    IconButton(onClick = { files.remove(f) }, enabled = !sending) {
                        Icon(Icons.Outlined.Close, contentDescription = "Remove ${f.name}", tint = C.muted, modifier = Modifier.size(17.dp))
                    }
                }
            }
        }
    }
}
