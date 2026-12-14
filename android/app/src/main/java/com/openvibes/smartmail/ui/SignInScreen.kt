package com.openvibes.smartmail.ui

import android.os.Build
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.NotificationsActive
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.openvibes.smartmail.Api
import com.openvibes.smartmail.ApiException
import com.openvibes.smartmail.AppModel
import com.openvibes.smartmail.AuthState
import com.openvibes.smartmail.R
import com.openvibes.smartmail.serverUrl
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun SignInScreen(
    model: AppModel,
    askNotificationsStep: Boolean,
    requestNotifications: (onDone: () -> Unit) -> Unit,
) {
    if (askNotificationsStep) {
        NotificationPermissionStep(
            onAllow = { requestNotifications { model.finishNotificationsStep() } },
            onSkip = { model.finishNotificationsStep() },
        )
        return
    }

    val scope = rememberCoroutineScope()
    var server by remember { mutableStateOf(model.store.server) }
    var email by remember { mutableStateOf(model.store.email) }
    var password by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var showPassword by remember { mutableStateOf(false) }
    var authState by remember { mutableStateOf<AuthState?>(null) }
    var createMode by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    // Quietly probe /auth/state when the server address looks complete so "Create the owner account" appears right away.
    LaunchedEffect(server) {
        authState = null
        val url = serverUrl(server) ?: return@LaunchedEffect
        delay(500)
        try {
            val state = Api(url, null).authState()
            authState = state
            if (state.needsOwner) createMode = true
        } catch (_: Exception) {
        }
    }

    fun submit() {
        if (busy) return
        val url = serverUrl(server)
        if (url == null) {
            error = "Enter a server address like http://100.64.0.1:8770"
            return
        }
        val cleanEmail = email.trim()
        if (cleanEmail.isEmpty() || '@' !in cleanEmail) {
            error = "Enter your email address"
            return
        }
        if (password.isEmpty()) {
            error = "Enter your password"
            return
        }
        if (createMode && password.length < 10) {
            error = "Passwords must be at least 10 characters"
            return
        }
        busy = true
        error = null
        scope.launch {
            try {
                val api = Api(url, null)
                val state = authState ?: try { api.authState().also { authState = it } } catch (_: Exception) { null }
                if (!createMode && state?.needsOwner == true) {
                    createMode = true
                    busy = false
                    error = "This server has no owner yet. Enter your name to create the owner account."
                    return@launch
                }
                val (token, user) = if (createMode) {
                    api.register(cleanEmail, password, name.trim().ifEmpty { cleanEmail.substringBefore('@') })
                } else {
                    api.login(cleanEmail, password, Api.device(Build.MODEL))
                }
                model.completeSignIn(url, token, user)
            } catch (e: ApiException) {
                error = e.message ?: "Sign in failed"
            } finally {
                busy = false
            }
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(C.bg)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 28.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .size(44.dp)
                    .clip(CardRadius)
                    .background(C.surface)
                    .border(1.dp, C.line, CardRadius),
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(R.drawable.ic_launcher_foreground),
                    contentDescription = "Smart Mail",
                    modifier = Modifier.size(42.dp),
                )
            }
            Spacer(Modifier.width(12.dp))
            Column {
                Text("Smart Mail", fontSize = 22.sp, fontWeight = FontWeight.SemiBold, color = C.text)
                Text("The inbox your agents write to.", fontSize = 13.sp, color = C.muted)
            }
        }

        Spacer(Modifier.height(28.dp))

        if (authState?.needsOwner == true) {
            Box(
                Modifier
                    .fillMaxWidth()
                    .clip(SmallRadius)
                    .background(C.accentSoft)
                    .border(1.dp, C.accent.copy(alpha = 0.4f), SmallRadius)
                    .padding(12.dp)
            ) {
                Text(
                    "New server detected. Create the owner account below to claim this inbox.",
                    color = C.text,
                    fontSize = 13.sp,
                    lineHeight = 18.sp,
                )
            }
            Spacer(Modifier.height(16.dp))
        }

        Kicker("Server")
        Spacer(Modifier.height(6.dp))
        OutlinedTextField(
            value = server,
            onValueChange = { server = it; error = null },
            placeholder = { Text("http://100.64.0.1:8770", color = C.faint) },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
            colors = fieldColors(),
            shape = SmallRadius,
            modifier = Modifier.fillMaxWidth(),
        )

        Spacer(Modifier.height(14.dp))

        if (createMode) {
            Kicker("Your name")
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(
                value = name,
                onValueChange = { name = it; error = null },
                placeholder = { Text("Owner name", color = C.faint) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                colors = fieldColors(),
                shape = SmallRadius,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(14.dp))
        }

        Kicker("Email")
        Spacer(Modifier.height(6.dp))
        OutlinedTextField(
            value = email,
            onValueChange = { email = it; error = null },
            placeholder = { Text("you@example.com", color = C.faint) },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
            colors = fieldColors(),
            shape = SmallRadius,
            modifier = Modifier.fillMaxWidth(),
        )

        Spacer(Modifier.height(14.dp))

        Kicker("Password")
        Spacer(Modifier.height(6.dp))
        OutlinedTextField(
            value = password,
            onValueChange = { password = it; error = null },
            placeholder = { Text(if (createMode) "At least 10 characters" else "Password", color = C.faint) },
            singleLine = true,
            visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { submit() }),
            trailingIcon = {
                IconButton(onClick = { showPassword = !showPassword }) {
                    Icon(
                        if (showPassword) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility,
                        contentDescription = if (showPassword) "Hide password" else "Show password",
                        tint = C.muted,
                    )
                }
            },
            colors = fieldColors(),
            shape = SmallRadius,
            modifier = Modifier.fillMaxWidth(),
        )

        error?.let { msg ->
            Spacer(Modifier.height(12.dp))
            Text(msg, color = C.urgent, fontSize = 13.sp, lineHeight = 18.sp)
        }

        Spacer(Modifier.height(20.dp))

        Button(
            onClick = { submit() },
            enabled = !busy,
            shape = SmallRadius,
            colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
            modifier = Modifier.fillMaxWidth().height(48.dp),
        ) {
            if (busy) {
                CircularProgressIndicator(strokeWidth = 2.dp, color = C.accentInk, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(10.dp))
            }
            Text(
                when {
                    createMode && authState?.needsOwner == true -> "Create the owner account"
                    createMode -> "Create account"
                    else -> "Sign in"
                },
                fontWeight = FontWeight.SemiBold,
                fontSize = 15.sp,
            )
        }

        if (authState?.needsOwner == true || authState?.registrationOpen == true) {
            Spacer(Modifier.height(8.dp))
            TextButton(
                onClick = { createMode = !createMode; error = null },
                modifier = Modifier.align(Alignment.CenterHorizontally),
            ) {
                Text(
                    if (createMode) "Already have an account? Sign in"
                    else if (authState?.needsOwner == true) "Create the owner account"
                    else "Create an account",
                    color = C.accent,
                    fontSize = 13.5.sp,
                )
            }
        }
    }
}

@Composable
private fun NotificationPermissionStep(
    onAllow: () -> Unit,
    onSkip: () -> Unit,
) {
    Column(
        Modifier
            .fillMaxSize()
            .background(C.bg)
            .statusBarsPadding()
            .navigationBarsPadding()
            .padding(horizontal = 24.dp, vertical = 32.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Box(
            Modifier
                .size(48.dp)
                .clip(CardRadius)
                .background(C.accentSoft)
                .border(1.dp, C.accent.copy(alpha = 0.4f), CardRadius),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Outlined.NotificationsActive, contentDescription = null, tint = C.accent, modifier = Modifier.size(24.dp))
        }

        Spacer(Modifier.height(20.dp))
        Text("Turn on notifications", fontSize = 22.sp, fontWeight = FontWeight.SemiBold, color = C.text)
        Spacer(Modifier.height(10.dp))
        Text(
            "Smart Mail alerts you by priority when an agent is blocked or waiting on a question, and lets you reply straight from the notification.",
            color = C.muted,
            fontSize = 15.sp,
            lineHeight = 22.sp,
        )

        Spacer(Modifier.height(20.dp))
        Column(
            Modifier
                .fillMaxWidth()
                .clip(CardRadius)
                .background(C.surface)
                .border(1.dp, C.line, CardRadius)
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            TierRow("Urgent", "Sound and vibration, even during quiet hours.", C.urgent)
            TierRow("Important", "High-priority mail and questions waiting for a reply.", C.high)
            TierRow("Quiet", "Silent updates that can wait until you look.", C.muted)
        }

        Spacer(Modifier.height(24.dp))
        Button(
            onClick = onAllow,
            shape = SmallRadius,
            colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
            modifier = Modifier.fillMaxWidth().height(48.dp),
        ) {
            Text("Allow notifications", fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
        }
        Spacer(Modifier.height(8.dp))
        TextButton(
            onClick = onSkip,
            modifier = Modifier.align(Alignment.CenterHorizontally),
        ) {
            Text("Not now", color = C.muted, fontSize = 14.sp)
        }
    }
}

@Composable
private fun TierRow(title: String, detail: String, color: androidx.compose.ui.graphics.Color) {
    Row(verticalAlignment = Alignment.Top) {
        Box(
            Modifier
                .padding(top = 6.dp)
                .size(7.dp)
                .clip(androidx.compose.foundation.shape.RoundedCornerShape(2.dp))
                .background(color)
        )
        Spacer(Modifier.width(10.dp))
        Column {
            Text(title, color = C.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Text(detail, color = C.muted, fontSize = 12.5.sp, lineHeight = 17.sp)
        }
    }
}
